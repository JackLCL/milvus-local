"""PyMilvus closed-loop client for standalone.py, separated from service CPU sets."""

import concurrent.futures as futures
import multiprocessing as mp
import os
from contextlib import closing
from pathlib import Path
from threading import Barrier
from time import perf_counter, process_time, sleep

import numpy as np
from pymilvus import MilvusClient


def server_cpu(pids):
    # Milvus runs as a child of tini in Compose.
    ticks = 0
    seen = set()
    todo = list(pids)
    while todo:
        pid = todo.pop()
        if pid in seen:
            continue
        seen.add(pid)
        stat = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        ticks += int(stat[11]) + int(stat[12])
        todo.extend(
            map(int, Path(f"/proc/{pid}/task/{pid}/children").read_text().split())
        )
    return ticks / os.sysconf("SC_CLK_TCK")


def query(db, data):
    res = db.search(
        "perf",
        data=data,
        limit=10,
        search_params={"metric_type": "COSINE", "params": {"ef": 128}},
        consistency_level="Strong",
        timeout=30,
    )
    if len(res) != len(data) or any(len(r) != 10 for r in res):
        raise RuntimeError("short search result")
    return res


def worker(pipe, uris, vectors, slot):
    dbs = {k: MilvusClient(uri, timeout=30) for k, uri in uris.items()}
    inputs = {
        n: [vectors[i : i + n] for i in range(0, len(vectors), n)] for n in [1, 16]
    }
    with futures.ThreadPoolExecutor(4) as threads:
        for db in dbs.values():
            query(db, inputs[1][slot])
        pipe.send(True)
        while True:
            cmd = pipe.recv()
            if cmd is None:
                break
            name, lanes, nq, duration = cmd
            db = dbs[name]
            samples = inputs[nq]
            start = cpu = None

            def synchronize():
                # The last warmed thread asks the parent for a shared start time.
                nonlocal start, cpu
                pipe.send(True)
                start = pipe.recv()
                if start is not None:
                    sleep(max(0, start - perf_counter()))
                    cpu = process_time()

            ready = Barrier(lanes, action=synchronize, timeout=90)

            def run(lane):
                times = []
                i = (slot * 97 + lane * 53) % len(samples)
                # Warm each thread and gRPC connection before the timed window.
                for _ in range(3):
                    query(db, samples[i])
                ready.wait()
                if start is None:
                    return
                while perf_counter() < start + duration:
                    t = perf_counter()
                    query(db, samples[i])
                    times.append((perf_counter() - t) * 1e3)
                    i = (i + 1) % len(samples)
                return times, perf_counter()

            results = list(threads.map(run, range(lanes)))
            if start is None:
                break
            used = process_time() - cpu
            pipe.send(
                (
                    [v for times, _ in results for v in times],
                    max(t for _, t in results),
                    used,
                )
            )
        for db in dbs.values():
            db.close()


def compare(endpoints, q, truth, work, record, rss):
    uris = {k: v[0] for k, v in endpoints.items()}
    vectors = q.tolist()
    for name, uri in uris.items():
        with closing(MilvusClient(uri, timeout=30)) as db:
            correct = 0
            for i, x in enumerate(vectors):
                ids = {int(h["id"]) for h in query(db, [x])[0]}
                correct += len(ids.intersection(truth[i]))
            record(
                target=name,
                phase="accuracy",
                queries=len(vectors),
                recall_at_10=correct / (10 * len(vectors)),
                rss_mib=rss(endpoints[name][1]),
            )
    ctx = mp.get_context("spawn")
    pool = []
    try:
        for slot in range(4):
            parent, child = ctx.Pipe()
            proc = ctx.Process(target=worker, args=(child, uris, vectors, slot))
            proc.start()
            child.close()
            pool.append((proc, parent))
        for _, pipe in pool:
            if not pipe.poll(90) or not pipe.recv():
                raise RuntimeError("worker did not start")
        keys = list(uris)
        for rep in range(3):
            for parallel, nq in ((1, 1), (16, 1), (4, 16)):
                for name in keys[rep:] + keys[:rep]:
                    duration = 3
                    active = pool[: min(4, parallel)]
                    for _, p in active:
                        p.send((name, parallel // len(active), nq, duration))
                    for _, p in active:
                        if not p.poll(90) or not p.recv():
                            raise TimeoutError("worker warmup timeout")
                    start = perf_counter() + 0.25
                    for _, p in active:
                        p.send(start)
                    sleep(max(0, start - perf_counter()))
                    initial = server_cpu(endpoints[name][1])
                    times = []
                    cpu = 0
                    finish = start
                    for _, p in active:
                        if not p.poll(45):
                            raise TimeoutError("worker timeout")
                        latencies, end, used = p.recv()
                        times.extend(latencies)
                        cpu += used
                        finish = max(end, finish)
                    span = finish - start
                    assert len(times) > 20
                    med, p95, p99 = np.percentile(times, [50, 95, 99])
                    record(
                        target=name,
                        phase="search",
                        rep=rep + 1,
                        concurrency=parallel,
                        nq=nq,
                        requests=len(times),
                        seconds=round(span, 4),
                        vectors_s=round(len(times) * nq / span, 1),
                        p50_ms=round(med, 3),
                        p95_ms=round(p95, 3),
                        p99_ms=round(p99, 3),
                        client_cores=round(cpu / span, 2),
                        server_cores=round(
                            (server_cpu(endpoints[name][1]) - initial) / span, 2
                        ),
                        rss_mib=rss(endpoints[name][1]),
                    )
    finally:
        for proc, p in pool:
            if proc.is_alive():
                try:
                    p.send(None)
                except (OSError, EOFError):
                    pass
        for proc, _ in pool:
            proc.join(timeout=5)
            if proc.is_alive():
                proc.terminate()
                proc.join(timeout=3)
