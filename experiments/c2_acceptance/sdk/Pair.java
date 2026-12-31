import com.google.gson.Gson;
import com.google.gson.JsonObject;
import io.milvus.v2.client.ConnectConfig;
import io.milvus.v2.client.MilvusClientV2;
import io.milvus.v2.common.*;
import io.milvus.v2.exception.MilvusClientException;
import io.milvus.v2.service.collection.request.*;
import io.milvus.v2.service.index.request.*;
import io.milvus.v2.service.utility.request.FlushReq;
import io.milvus.v2.service.vector.request.*;
import io.milvus.v2.service.vector.request.data.FloatVec;
import io.milvus.v2.service.vector.response.QueryResp;
import java.util.List;
import java.util.stream.Collectors;

public class Pair {
    static final String SHARED = "pair_interop";
    static final String N = "pair_java";
    static final Gson JSON = new Gson();
    static final List<String> FIELDS = List.of("id", "label");

    static void record(String name, Object value) {
        System.out.println("PAIR " + JSON.toJson(List.of(name, value)));
    }
    static void errorCode(String name, Runnable call) {
        try {
            call.run();
            record(name, 0);
        } catch (MilvusClientException ex) {
            record(name, ex.getServerErrCode());
        }
    }
    static JsonObject row(long id, String label, float... v) {
        var o = new JsonObject();
        o.addProperty("id", id);
        o.addProperty("label", label);
        o.add("vector", JSON.toJsonTree(v));
        return o;
    }
    static List<String> rows(List<QueryResp.QueryResult> result) {
        return result.stream()
                .map(r
                        -> Long.parseLong(r.getEntity().get("id").toString()) + ":"
                                + r.getEntity().get("label"))
                .sorted()
                .collect(Collectors.toList());
    }
    static List<String> query(MilvusClientV2 c) {
        return rows(c.query(QueryReq.builder()
                                     .collectionName(N)
                                     .filter("id > 0")
                                     .outputFields(FIELDS)
                                     .consistencyLevel(ConsistencyLevel.STRONG)
                                     .build())
                            .getQueryResults());
    }
    static List<Long> search(MilvusClientV2 c, String expr) {
        var q = SearchReq.builder()
                        .collectionName(N)
                        .filter(expr)
                        .annsField("vector")
                        .limit(3)
                        .consistencyLevel(ConsistencyLevel.STRONG)
                        .data(List.of(new FloatVec(new float[] {1, 0, 0, 0})))
                        .build();
        return c.search(q)
                .getSearchResults()
                .get(0)
                .stream()
                .map(r -> Long.parseLong(r.getId().toString()))
                .collect(Collectors.toList());
    }
    public static void main(String[] args) {
        var settings = ConnectConfig.builder().uri(args[0]).build();
        var c = new MilvusClientV2(settings);
        if (args.length > 1) {
            try {
                var all = QueryReq.builder()
                                  .collectionName(SHARED)
                                  .filter("id > 0")
                                  .outputFields(FIELDS)
                                  .consistencyLevel(ConsistencyLevel.STRONG)
                                  .build();
                record("cross_query", rows(c.query(all).getQueryResults()));
                var req = SearchReq.builder()
                                  .collectionName(SHARED)
                                  .annsField("vector")
                                  .limit(4)
                                  .data(List.of(new FloatVec(new float[] {4, 3, 2, 1})))
                                  .consistencyLevel(ConsistencyLevel.STRONG)
                                  .build();
                record("cross_search",
                        c.search(req)
                                .getSearchResults()
                                .get(0)
                                .stream()
                                .map(r -> r.getId().toString())
                                .collect(Collectors.toList()));
            } finally {
                c.close();
            }
            return;
        }
        var has = HasCollectionReq.builder().collectionName(N).build();
        var load = LoadCollectionReq.builder().collectionName(N).sync(true).build();
        try {
            errorCode("missing",
                    ()
                            -> c.describeCollection(
                                    DescribeCollectionReq.builder().collectionName(N).build()));
            var schema = MilvusClientV2.CreateSchema();
            schema.addField(AddFieldReq.builder()
                                    .fieldName("id")
                                    .dataType(DataType.Int64)
                                    .isPrimaryKey(true)
                                    .autoID(false)
                                    .build());
            schema.addField(AddFieldReq.builder()
                                    .fieldName("vector")
                                    .dataType(DataType.FloatVector)
                                    .dimension(4)
                                    .build());
            schema.addField(AddFieldReq.builder()
                                    .fieldName("label")
                                    .dataType(DataType.VarChar)
                                    .maxLength(128)
                                    .build());
            c.createCollection(CreateCollectionReq.builder()
                                       .collectionName(N)
                                       .collectionSchema(schema)
                                       .consistencyLevel(ConsistencyLevel.STRONG)
                                       .enableDynamicField(false)
                                       .build());
            record("created", c.hasCollection(has));
            var index = IndexParam.builder()
                                .fieldName("vector")
                                .indexName("visible")
                                .indexType(IndexParam.IndexType.FLAT)
                                .metricType(IndexParam.MetricType.COSINE)
                                .build();
            c.createIndex(
                    CreateIndexReq.builder().collectionName(N).indexParams(List.of(index)).build());
            record("indexes", c.listIndexes(ListIndexesReq.builder().collectionName(N).build()));
            c.loadCollection(load);
            record("loaded", true);
            var initial = List.of(row(11, "beta", 1, 0, 0, 0), row(22, "alpha", .8f, .6f, 0, 0),
                    row(33, "alpha", 0, 1, 0, 0));
            record("inserted",
                    c.insert(InsertReq.builder().collectionName(N).data(initial).build())
                            .getInsertCnt());
            record("search", search(c, ""));
            record("filtered", search(c, "label == 'alpha'"));
            record("query", query(c));
            var get = GetReq.builder()
                              .collectionName(N)
                              .ids(List.of(22L))
                              .outputFields(FIELDS)
                              .consistencyLevel(ConsistencyLevel.STRONG)
                              .build();
            record("get", rows(c.get(get).getQueryResults()));
            errorCode("bad_filter",
                    ()
                            -> c.query(QueryReq.builder()
                                               .collectionName(N)
                                               .filter("id >")
                                               .outputFields(List.of("id"))
                                               .build()));
            record("upserted",
                    c.upsert(UpsertReq.builder()
                                     .collectionName(N)
                                     .data(List.of(row(22, "更新", 0, 0, 1, 0)))
                                     .build())
                            .getUpsertCnt());
            record("updated", query(c));
            record("deleted",
                    c.delete(DeleteReq.builder().collectionName(N).ids(List.of(33L)).build())
                            .getDeleteCnt());
            record("remaining", query(c));
            c.flush(FlushReq.builder().collectionNames(List.of(N)).build());
            record("flushed", true);
            c.releaseCollection(ReleaseCollectionReq.builder().collectionName(N).build());
            record("released", true);
            c.loadCollection(load);
            record("reloaded", query(c));
        } finally {
            c.close();
        }
        var another = new MilvusClientV2(settings);
        try {
            record("reconnected", query(another));
            another.dropCollection(DropCollectionReq.builder().collectionName(N).build());
            record("absent", !another.hasCollection(has));
            record("cross_insert",
                    another.insert(InsertReq.builder()
                                           .collectionName(SHARED)
                                           .data(List.of(
                                                   row(9007199254740997L, "Java中文", 0, 0, 1, 0)))
                                           .build())
                            .getInsertCnt());
        } finally {
            another.close();
        }
    }
}
