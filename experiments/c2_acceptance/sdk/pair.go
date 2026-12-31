//go:build ignore

package main

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"sort"
	"time"

	"github.com/milvus-io/milvus/client/v3/column"
	"github.com/milvus-io/milvus/client/v3/entity"
	"github.com/milvus-io/milvus/client/v3/index"
	m "github.com/milvus-io/milvus/client/v3/milvusclient"
)

func must(err error) {
	if err != nil {
		panic(err)
	}
}
func val[T any](v T, err error) T { must(err); return v }
func record(step string, x any)   { fmt.Println("PAIR " + string(val(json.Marshal([]any{step, x})))) }
func rows(r m.ResultSet) []string {
	out := []string{}
	for i := 0; i < r.ResultCount; i++ {
		out = append(out, fmt.Sprintf("%d:%s", val(r.GetColumn("id").GetAsInt64(i)), val(r.GetColumn("label").GetAsString(i))))
	}
	sort.Strings(out)
	return out
}
func main() {
	ctx, cancel := context.WithTimeout(context.Background(), 110*time.Second)
	defer cancel()
	connect := func() *m.Client { return val(m.New(ctx, &m.ClientConfig{Address: os.Args[1]})) }
	c := connect()
	defer func() { c.Close(ctx) }()
	const shared = "pair_interop"
	if len(os.Args) > 2 {
		record("cross_query", rows(val(c.Query(ctx, m.NewQueryOption(shared).WithFilter("id > 0").WithOutputFields("id", "label").WithConsistencyLevel(entity.ClStrong)))))
		res := val(c.Search(ctx, m.NewSearchOption(shared, 4, []entity.Vector{entity.FloatVector{4, 3, 2, 1}}).WithANNSField("vector").WithConsistencyLevel(entity.ClStrong)))
		ids := []string{}
		for i := 0; i < res[0].ResultCount; i++ {
			ids = append(ids, fmt.Sprint(val(res[0].IDs.GetAsInt64(i))))
		}
		record("cross_search", ids)
		return
	}
	n := "pair_go"
	_, err := c.DescribeCollection(ctx, m.NewDescribeCollectionOption(n))
	record("missing", m.ErrorCode(err))
	schema := entity.NewSchema().WithDynamicFieldEnabled(false).
		WithField(entity.NewField().WithName("id").WithDataType(entity.FieldTypeInt64).WithIsPrimaryKey(true)).
		WithField(entity.NewField().WithName("vector").WithDataType(entity.FieldTypeFloatVector).WithDim(4)).
		WithField(entity.NewField().WithName("label").WithDataType(entity.FieldTypeVarChar).WithMaxLength(128))
	must(c.CreateCollection(ctx, m.NewCreateCollectionOption(n, schema).WithConsistencyLevel(entity.ClStrong)))
	record("created", val(c.HasCollection(ctx, m.NewHasCollectionOption(n))))
	must(val(c.CreateIndex(ctx, m.NewCreateIndexOption(n, "vector", index.NewFlatIndex(entity.COSINE)).WithIndexName("visible"))).Await(ctx))
	record("indexes", val(c.ListIndexes(ctx, m.NewListIndexOption(n))))
	load := func() { task := val(c.LoadCollection(ctx, m.NewLoadCollectionOption(n))); must(task.Await(ctx)) }
	load()
	record("loaded", true)
	r := val(c.Insert(ctx, m.NewColumnBasedInsertOption(n).WithInt64Column("id", []int64{11, 22, 33}).
		WithVarcharColumn("label", []string{"beta", "alpha", "alpha"}).
		WithFloatVectorColumn("vector", 4, [][]float32{{1, 0, 0, 0}, {.8, .6, 0, 0}, {0, 1, 0, 0}})))
	record("inserted", r.InsertCount)
	search := func(expr string) []int64 {
		res := val(c.Search(ctx, m.NewSearchOption(n, 3, []entity.Vector{entity.FloatVector{1, 0, 0, 0}}).WithFilter(expr).WithANNSField("vector").WithConsistencyLevel(entity.ClStrong)))
		hits := []int64{}
		for j := 0; j < res[0].ResultCount; j++ {
			hits = append(hits, val(res[0].IDs.GetAsInt64(j)))
		}
		return hits
	}
	query := func() []string {
		return rows(val(c.Query(ctx, m.NewQueryOption(n).WithFilter("id > 0").WithOutputFields("id", "label").WithConsistencyLevel(entity.ClStrong))))
	}
	record("search", search(""))
	record("filtered", search("label == 'alpha'"))
	record("query", query())
	record("get", rows(val(c.Get(ctx, m.NewQueryOption(n).WithIDs(column.NewColumnInt64("id", []int64{22})).WithOutputFields("id", "label").WithConsistencyLevel(entity.ClStrong)))))
	_, err = c.Query(ctx, m.NewQueryOption(n).WithFilter("id >").WithOutputFields("id"))
	record("bad_filter", m.ErrorCode(err))
	up := val(c.Upsert(ctx, m.NewColumnBasedInsertOption(n).WithInt64Column("id", []int64{22}).WithVarcharColumn("label", []string{"更新"}).WithFloatVectorColumn("vector", 4, [][]float32{{0, 0, 1, 0}})))
	record("upserted", up.UpsertCount)
	record("updated", query())
	del := val(c.Delete(ctx, m.NewDeleteOption(n).WithInt64IDs("id", []int64{33})))
	record("deleted", del.DeleteCount)
	record("remaining", query())
	must(val(c.Flush(ctx, m.NewFlushOption(n))).Await(ctx))
	record("flushed", true)
	must(c.ReleaseCollection(ctx, m.NewReleaseCollectionOption(n)))
	record("released", true)
	load()
	record("reloaded", query())
	must(c.Close(ctx))
	c = connect()
	record("reconnected", query())
	must(c.DropCollection(ctx, m.NewDropCollectionOption(n)))
	record("absent", !val(c.HasCollection(ctx, m.NewHasCollectionOption(n))))
	cross := val(c.Insert(ctx, m.NewColumnBasedInsertOption(shared).WithInt64Column("id", []int64{9007199254740995}).
		WithVarcharColumn("label", []string{"Go中文"}).
		WithFloatVectorColumn("vector", 4, [][]float32{{0, 1, 0, 0}})))
	record("cross_insert", cross.InsertCount)
}
