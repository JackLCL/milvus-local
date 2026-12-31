"""Standalone replication controls, never connect two instances or simulate a promotion."""
import base64
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit

import grpc
from google.protobuf.message_factory import GetMessageClass

from compare import differences
from pair import save
from surface import methods, service

SCOPES = {
    'GetReplicateInfo': 'Primary on a real physical channel, no active or salvage checkpoint',
    'UpdateReplicateConfiguration': 'Current primary only, no topology edges, read back and repeat',
    'DumpMessages': 'Real single-row insert on the native WAL with a bounded time window',
    'CreateReplicateStream': 'Primary receiving its own test insert from a fictitious source, expect no confirmation',
    'ReplicateMessage': 'Legacy API with the test insert payload, unsupported in streaming mode',
}


def run(uri, c, record):
    assert urlsplit(uri).hostname == '127.0.0.1'
    desc = {m.name: m for m in methods()}
    with grpc.insecure_channel(urlsplit(uri).netloc) as ch:
        def call(name, **kw):
            m = desc[name]
            req = GetMessageClass(m.input_type)(**kw)
            klass = GetMessageClass(m.output_type)
            mode = 'stream_stream' if m.client_streaming else 'unary_stream' if m.server_streaming else 'unary_unary'
            rpc = getattr(ch, mode)('/'+service+'/'+name,
                                    request_serializer=lambda x: x.SerializeToString(),
                                    response_deserializer=klass.FromString)
            if m.client_streaming:
                return rpc(iter([req]), timeout=15, metadata=(('cluster-id', 'fixture'),))
            return rpc(req, timeout=15)

        name = 'WalProbe'
        c.create_collection(name, dimension=2, num_shards=1, consistency_level='Strong')
        info = call('DescribeCollection', collection_name=name)
        vc, = info.virtual_channel_names
        pc, = info.physical_channel_names
        assert vc.startswith(pc+'_') and pc.startswith('by-dev-rootcoord-dml_')
        cp = call('GetReplicateInfo', source_cluster_id='fixture', target_pchannel=pc)
        record('GetReplicateInfo', live=cp.HasField('checkpoint'), salvage=cp.HasField('salvage_checkpoint'),
               met=not cp.ListFields())
        before = call('GetReplicateConfiguration')
        assert before.status.code == 0 and not before.configuration.clusters
        channels = ['by-dev-rootcoord-dml_'+str(i) for i in range(16)]
        cfg = dict(clusters=[dict(cluster_id='by-dev', pchannels=channels,
                                  connection_param=dict(uri='http://127.0.0.1:19530'))])
        status = call('UpdateReplicateConfiguration', replicate_configuration=cfg)
        after = call('GetReplicateConfiguration')
        repeated = call('UpdateReplicateConfiguration', replicate_configuration=cfg)
        valid = (not after.status.code and len(after.configuration.clusters) == 1
                 and not after.configuration.cross_cluster_topology
                 and after.configuration.clusters[0].cluster_id == 'by-dev'
                 and list(after.configuration.clusters[0].pchannels) == channels
                 and after.configuration.clusters[0].connection_param.uri == 'http://127.0.0.1:19530'
                 and call('GetReplicateConfiguration') == after)
        record('UpdateReplicateConfiguration', first=status.code, repeat=repeated.code,
               readback=valid, channels=len(channels), met=valid and status.code == repeated.code == 0)
        # Never exercise the receive path without confirming this is a primary with zero peers.
        assert valid and status.code == repeated.code == 0

        # Use the actual mutation timestamp from PyMilvus. Proxy AllocTimestamp uses
        # a separate allocator, so its surrounding calls do not bound a WAL insert.
        def insert(pk, label):
            result = c._get_connection().insert_rows(
                name, [{'id': pk, 'vector': [1., 2.], 'text': label}], timeout=15,
                context=c._generate_call_context())
            assert result.insert_count == 1
            return result.timestamp

        end = insert(901, 'isolated-wal-check')
        assert end > 0
        wp = sys.argv[2] == 'local'
        # Woodpecker LogMessageIdData(0,0) with an explicit zero on field 1.
        mid = dict(WAL_name=4, id=base64.b64encode(b'\x08\x00').decode()) if wp else dict(WAL_name=1, id='0')
        stream = call('DumpMessages', pchannel=pc, start_message_id=mid, include_start_message=True,
                      start_timetick=0, end_timetick=end)
        matches = []
        for row in stream:
            msg = row.message
            assert row.HasField('message')
            if b'isolated-wal-check' in msg.payload:
                matches.append(msg)
        good = (len(matches) == 1 and matches[0].id.WAL_name == mid['WAL_name']
                and matches[0].properties.get('_vc') == vc and matches[0].properties.get('_t') == '2'
                and int(matches[0].properties['_tt'], 36) == end)
        record('DumpMessages', insert_count=len(matches), met=good)
        assert good
        msg, = matches
        legacy = call('ReplicateMessage', channel_name=pc, BeginTs=end, EndTs=end, Msgs=[msg.payload])
        unsupported = 'not supported in streaming mode' in legacy.status.reason
        record('ReplicateMessage', code=legacy.status.code, unsupported=unsupported,
               met=legacy.status.code == 2 and unsupported)
        req = dict(source_cluster_id='fixture', message=msg)
        replies = list(call('CreateReplicateStream', replicate_message=req))
        c.flush(name)
        count = c.query(name, output_fields=['count(*)'])[0]['count(*)']
        # Check the WAL as well. A duplicate primary key can be hidden by query().
        fence = insert(902, 'end-of-probe')
        subsequent = call('DumpMessages', pchannel=pc, start_message_id=msg.id,
                          include_start_message=False, end_timetick=fence)
        payloads = [row.message.payload for row in subsequent]
        copies = sum(b'isolated-wal-check' in p for p in payloads)
        fenced = sum(b'end-of-probe' in p for p in payloads) == 1
        record('CreateReplicateStream', confirmations=len(replies), row_count_before_fence=count,
               replayed_in_wal=copies, fence=fenced,
               met=len(replies) == 0 and count == 1 and not copies and fenced)


if __name__ == '__main__':
    out = Path(sys.argv[1])
    left, right = [json.loads((out / (s + '.json')).read_text()) for s in ('local', 'compose')]
    diff = differences(left, right, set(SCOPES))
    cases = {k: dict(scope=v, local=left.get(k), compose=right.get(k)) for k, v in SCOPES.items()}
    review = dict(version='3.0.8', expected=len(cases), matched=len(set(cases)-set(diff)),
                  wal=dict(local='Woodpecker', compose='RocksMQ'), cases=cases, diff=diff)
    save(out / 'diff.json', diff)
    save(out / 'review.json', review)
    print('replica', review['matched'], '/', review['expected'], 'differences', sorted(diff))
    sys.exit(int(bool(diff)))
