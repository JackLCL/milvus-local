import io.milvus.v2.client.ConnectConfig;
import io.milvus.v2.client.MilvusClientV2;
import io.milvus.v2.service.vector.request.SearchReq;
import io.milvus.v2.service.vector.request.data.FloatVec;
import java.util.List;

public class Check {
    public static void main(String[] args) {
        var db = new MilvusClientV2(ConnectConfig.builder().uri(args[0]).build());
        try {
            for (int i = 0; i < 2; ++i) {
                var req = SearchReq.builder()
                    .collectionName("onboard_notes")
                    .annsField("vector")
                    .data(List.of(new FloatVec(new float[] {1, 0, 0, 0})))
                    .filter(i == 0 ? "" : "team == 'alpha'")
                    .topK(1)
                    .outputFields(List.of("title"))
                    .build();
                var hit = db.search(req).getSearchResults().get(0).get(0);
                var title = hit.getEntity().get("title");
                if (Long.parseLong(hit.getId().toString()) != 2 - i ||
                    !(i == 0 ? "plane" : "train").equals(title)) {
                    throw new AssertionError("unexpected hit");
                }
                System.out.println(hit.getId() + " " + title + " " + hit.getScore());
            }
        } finally {
            db.close();
        }
    }
}
