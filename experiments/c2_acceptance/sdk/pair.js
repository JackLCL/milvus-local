'use strict';
const {MilvusClient, DataType} = require('@zilliz/milvus2-sdk-node');

const record = (key, value) => console.log('PAIR ' + JSON.stringify([key, value]));
const shared = {
    collection_name: 'pair_interop',
    consistency_level: 'Strong'
};
const req = {
    collection_name: 'pair_node'
};
const connect = () => new MilvusClient({address: process.argv[2], timeout: 30000});
function checked(out) {
    const st = out.status || out;
    if (Number(st.code || 0) !== 0 ||
        (st.error_code && !['Success', '0'].includes(String(st.error_code)))) {
        throw Error(JSON.stringify(st));
    }
    return out;
}
async function errorCode(fn) {
    try {
        const out = await fn();
        return Number((out.status || out).code || 0);
    } catch (e) {
        if (e.code === undefined) throw e;
        return Number(e.code);
    }
}

async function main() {
    let c = connect();
    const rows = out => checked(out).data.map(x => String(x.id) + ':' + x.label).sort();
    const query = async () => rows(await c.query({
        ...req,
        filter: 'id > 0',
        output_fields: ['id', 'label'],
        consistency_level: 'Strong'
    }));
    const search = async filter => checked(await c.search({
                                       ...req,
                                       data: [[1, 0, 0, 0]],
                                       anns_field: 'vector',
                                       filter,
                                       limit: 3,
                                       consistency_level: 'Strong'
                                   })).results.map(x => Number(x.id));
    try {
        if (process.argv[3] === 'read') {
            record('cross_query',
                   rows(await c.query(
                           {...shared, filter: 'id > 0', output_fields: ['id', 'label']})));
            const result = checked(await c.search(
                    {...shared, data: [[4, 3, 2, 1]], anns_field: 'vector', limit: 4}));
            record('cross_search', result.results.map(x => String(x.id)));
            return;
        }
        record('missing', await errorCode(() => c.describeCollection(req)));
        checked(await c.createCollection({
            ...req,
            consistency_level: 'Strong',
            enable_dynamic_field: false,
            fields: [
                {name: 'id', data_type: DataType.Int64, is_primary_key: true, autoID: false},
                {name: 'vector', data_type: DataType.FloatVector, dim: 4},
                {name: 'label', data_type: DataType.VarChar, max_length: 128}
            ]
        }));
        record('created', checked(await c.hasCollection(req)).value);
        checked(await c.createIndex({
            ...req,
            field_name: 'vector',
            index_name: 'visible',
            index_type: 'FLAT',
            metric_type: 'COSINE'
        }));
        record('indexes', checked(await c.listIndexes(req)).indexes);
        checked(await c.loadCollectionSync(req));
        record('loaded', true);
        const initial = [
            {id: 11, label: 'beta', vector: [1, 0, 0, 0]},
            {id: 22, label: 'alpha', vector: [0.8, 0.6, 0, 0]},
            {id: 33, label: 'alpha', vector: [0, 1, 0, 0]}
        ];
        record('inserted', Number(checked(await c.insert({...req, data: initial})).insert_cnt));
        record('search', await search(''));
        record('filtered', await search('label == \'alpha\''));
        record('query', await query());
        record('get', rows(await c.get({
                   ...req,
                   ids: [22],
                   output_fields: ['id', 'label'],
                   consistency_level: 'Strong'
               })));
        record('bad_filter',
               await errorCode(() => c.query({...req, filter: 'id >', output_fields: ['id']})));
        record('upserted', Number(checked(await c.upsert({
                                      ...req,
                                      data: [{id: 22, label: '更新', vector: [0, 0, 1, 0]}]
                                  })).upsert_cnt));
        record('updated', await query());
        record('deleted', Number(checked(await c.delete({...req, ids: [33]})).delete_cnt));
        record('remaining', await query());
        checked(await c.flushSync({collection_names: [req.collection_name]}));
        record('flushed', true);
        checked(await c.releaseCollection(req));
        record('released', true);
        checked(await c.loadCollectionSync(req));
        record('reloaded', await query());
        await c.closeConnection();
        c = connect();
        record('reconnected', await query());
        checked(await c.dropCollection(req));
        record('absent', !checked(await c.hasCollection(req)).value);
        // Keep the primary key as a decimal string beyond Number.MAX_SAFE_INTEGER.
        const one = {id: '9007199254740993', label: 'Node中文', vector: [1, 0, 0, 0]};
        record('cross_insert',
               Number(checked(await c.insert({...shared, data: [one]})).insert_cnt));
    } finally {
        await c.closeConnection();
    }
}
main().catch(err => {
    console.error(err);
    process.exitCode = 1;
});
