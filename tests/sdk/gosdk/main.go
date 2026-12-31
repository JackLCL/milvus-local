package main

import (
	"context"
	"fmt"
	"os"
	"time"

	"github.com/milvus-io/milvus/client/v3/entity"
	"github.com/milvus-io/milvus/client/v3/milvusclient"
)

func main() {
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer cancel()
	c, err := milvusclient.New(ctx, &milvusclient.ClientConfig{Address: os.Args[1]})
	if err != nil {
		panic(err)
	}
	defer c.Close(ctx)

	for _, tc := range []struct {
		filter string
		id     int64
		title  string
	}{{"", 2, "plane"}, {"team == 'alpha'", 1, "train"}} {
		option := milvusclient.NewSearchOption("onboard_notes", 1, []entity.Vector{entity.FloatVector{1, 0, 0, 0}}).
			WithANNSField("vector").WithOutputFields("title").WithFilter(tc.filter)
		result, err := c.Search(ctx, option)
		if err != nil {
			panic(err)
		}
		if len(result) != 1 || result[0].ResultCount != 1 {
			panic("expected exactly one search result")
		}
		id, err := result[0].IDs.GetAsInt64(0)
		if err != nil {
			panic(err)
		}
		title, err := result[0].GetColumn("title").GetAsString(0)
		if err != nil {
			panic(err)
		}
		if id != tc.id || title != tc.title {
			panic("unexpected hit")
		}
		fmt.Println(id, title, result[0].Scores[0])
	}
}
