const { MilvusClient } = require("@zilliz/milvus2-sdk-node");

async function main() {
  const db = new MilvusClient({ address: process.argv[2] });
  try {
    for (const [filter, id, title] of [
      ["", 2, "plane"],
      ["team == 'alpha'", 1, "train"],
    ]) {
      const res = await db.search({
        collection_name: "onboard_notes",
        data: [[1, 0, 0, 0]],
        anns_field: "vector",
        filter,
        limit: 1,
        output_fields: ["id", "title"],
      });
      const hit = res.results?.[0];
      if (Number(hit?.id) !== id || hit.title !== title) {
        throw Error(JSON.stringify(res));
      }
      console.log(hit.id, hit.title, hit.score);
    }
  } finally {
    await db.closeConnection();
  }
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
