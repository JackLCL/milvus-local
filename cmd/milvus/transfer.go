package main

import (
	"errors"
	"fmt"
	"net"
	"os"
	"regexp"
	"strings"
)

const transferHelp = `milvus backup [NEW_DIR] [--format snapshot|binlog] [--filter EXPR]
milvus restore DIR [--suffix _copy] [--strategy STRATEGY]
milvus migrate [DIR] --uri URL --storage S3_URL --bucket BUCKET [--root files] [--suffix _copy] [--strategy STRATEGY]
milvus migrate [DIR] --cloud CLUSTER_ID
Backup defaults to ./backup. Omit DIR on migrate to create and retain a fresh backup.
Use restore_snap (default) or import_snap for snapshots, merged_seg (default) or per_seg for binlogs.
Set TARGET_S3_ACCESS_KEY and TARGET_S3_SECRET_KEY for self-hosted targets.
Optional TARGET_S3_REGION, TARGET_MILVUS_USER and TARGET_MILVUS_PASSWORD.
For Zilliz Cloud set ZILLIZ_CLOUD_API_KEY. Cloud submission returns a job ID.
All commands support --json. Use only trusted Local backup directories.`

type transferOptions struct {
	dir, format, filter, strategy, suffix, cloud, cloudAPI string
	create                                                 bool
	target                                                 deployment
}

func parseTransfer(action string, args []string) (transferOptions, error) {
	o := transferOptions{}
	usageErr := fail("usage", transferHelp)
	flags := map[string]string{}
	for len(args) > 0 {
		a := args[0]
		args = args[1:]
		if !strings.HasPrefix(a, "-") {
			if o.dir != "" || a == "" {
				return o, usageErr
			}
			o.dir = a
			continue
		}
		k, v, ok := strings.Cut(a, "=")
		if !ok {
			if len(args) == 0 {
				return o, usageErr
			}
			v, args = args[0], args[1:]
		}
		if flags[k] != "" || v == "" || strings.HasPrefix(v, "--") {
			return o, usageErr
		}
		flags[k] = v
	}
	take := func(key string) string { v := flags[key]; delete(flags, key); return v }
	if action == "restore" && o.dir == "" {
		return o, usageErr
	}
	o.create = action == "backup" || o.dir == ""
	if o.create {
		o.format = take("--format")
		if o.format == "" {
			o.format = "snapshot"
		}
		if o.format != "snapshot" && o.format != "binlog" {
			return o, usageErr
		}
		o.filter = take("--filter")
		if o.dir == "" {
			o.dir = "backup"
			if action == "migrate" {
				o.dir += "-" + nonce(6)
			}
		}
	}
	if action == "migrate" {
		o.cloud = take("--cloud")
		uri := take("--uri")
		if (uri == "") == (o.cloud == "") {
			return o, usageErr
		}
		if o.cloud != "" {
			if !regexp.MustCompile(`^[A-Za-z0-9_-]+$`).MatchString(o.cloud) || os.Getenv("ZILLIZ_CLOUD_API_KEY") == "" {
				return o, fail("usage", "Set ZILLIZ_CLOUD_API_KEY and provide a valid --cloud CLUSTER_ID")
			}
			if o.cloudAPI = os.Getenv("MILVUS_CLOUD_ENDPOINT"); o.cloudAPI != "" {
				u, _, err := endpoint(o.cloudAPI, 80)
				if err != nil || !net.ParseIP(u.Hostname()).IsLoopback() {
					return o, fail("usage", "Custom Cloud API is for loopback tests only")
				}
			}
		} else {
			s := objectStore{take("--storage"), take("--bucket"), os.Getenv("TARGET_S3_REGION"), os.Getenv("TARGET_S3_ACCESS_KEY"), os.Getenv("TARGET_S3_SECRET_KEY")}
			if s.Region == "" {
				s.Region = "us-east-1"
			}
			root := take("--root")
			if root == "" {
				root = "files"
			}
			var err error
			o.target, err = newDeployment(uri, s, root)
			if err != nil {
				return o, err
			}
			o.target.user = os.Getenv("TARGET_MILVUS_USER")
			o.target.password = os.Getenv("TARGET_MILVUS_PASSWORD")
			if (o.target.user == "") != (o.target.password == "") {
				return o, fail("usage", "Set both TARGET_MILVUS_USER and TARGET_MILVUS_PASSWORD")
			}
		}
	}
	if action != "backup" && o.cloud == "" {
		o.suffix = take("--suffix")
		if o.suffix != "" && !identifier.MatchString(o.suffix) {
			return o, usageErr
		}
		o.strategy = take("--strategy")
	}
	if len(flags) != 0 {
		return o, usageErr
	}
	return o, nil
}

func (o *transferOptions) checkStrategy() error {
	if o.format == "snapshot" {
		if o.strategy == "" {
			o.strategy = "restore_snap"
		}
		if o.strategy == "restore_snap" || o.strategy == "import_snap" {
			return nil
		}
	} else {
		if o.strategy == "" {
			o.strategy = "merged_seg"
		}
		if o.strategy == "merged_seg" || o.strategy == "per_seg" {
			return nil
		}
	}
	return fail("usage", "Strategy does not match backup format")
}

func (a install) transfer(action string, args []string) (reply, error) {
	var result reply
	if len(args) == 1 && (args[0] == "--help" || args[0] == "-h") {
		return reply{Status: "help", Message: transferHelp}, nil
	}
	o, err := parseTransfer(action, args)
	if err != nil {
		return result, err
	}
	var source deployment
	if o.create || action == "restore" {
		source, err = a.localDeployment()
		if err != nil {
			return result, err
		}
		if action == "restore" {
			o.target = source
		}
	}
	var r receipt
	if !o.create {
		o.dir, err = transferDir(o.dir, a.root, false)
		if err != nil {
			return result, err
		}
		if err = r.check(o.dir, false); err != nil {
			return result, err
		}
		o.format = r.Format
	}
	if err = o.checkStrategy(); err != nil {
		return result, err
	}
	path, err := a.backupTool()
	if err != nil {
		return result, err
	}
	work, err := os.MkdirTemp(a.run, "backup-")
	if err != nil {
		return result, err
	}
	defer os.RemoveAll(work)
	b := backupRunner{path, work}
	if o.create {
		o.dir, err = transferDir(o.dir, a.root, true)
		if err != nil {
			return result, err
		}
		r, err = b.create(source, o.dir, o.format, o.filter)
		if err != nil {
			return result, err
		}
	}
	result = reply{Backup: o.dir, Name: r.Name, Format: r.Format, Collections: r.Collections}
	result.Message = fmt.Sprintf("%s backup of %d collection(s) at %s", r.Format, r.Collections, o.dir)
	switch {
	case action == "backup":
		result.Status = "backed_up"
	case o.cloud != "":
		cfg := deployment{}.config(o.dir, "", false)
		if o.cloudAPI != "" {
			cfg["zillizCloud"] = settings{"endpoint": o.cloudAPI}
		}
		result.JobID, err = b.run(cfg, "migrate", "--cluster_id", o.cloud, "-n", r.Name)
		result.Status = "submitted"
		result.Message += "\nZilliz Cloud migration job " + result.JobID + " submitted. Check completion in the console."
	default:
		stage := ""
		if r.Format == "snapshot" {
			stage = "restore_" + nonce(12)
			result.Stage = stage + "/" + r.Name + "/"
		}
		err = b.restore(o.target, o.dir, r, o.strategy, o.suffix, stage)
		result.Status = "restored"
		if action == "migrate" {
			result.Status = "migrated"
		}
	}
	if err != nil && o.create {
		var p *problem
		if errors.As(err, &p) {
			return result, fail(p.Code, "%s. Backup retained at %s", p.Message, o.dir)
		}
		return result, fmt.Errorf("%w. Backup retained at %s", err, o.dir)
	}
	return result, err
}
