package main

import (
	"fmt"
	"net"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
)

// The native reader loads milvus.yaml, default.yaml and user.yaml in order.
// Snapshot the last two in the private run directory so an unvalidated edit
// cannot hot-reload into a live server. Never rewrite the installed defaults.
type launchConfig struct {
	path, dir                 string
	legacy, selected          []byte
	params                    parameters
	instance                  instance
	level                     string
	authExplicit, authEnabled bool
	warnings                  []string
}

func configFlag(args []string) (string, error) {
	if len(args) == 0 {
		return "", nil
	}
	var path string
	if len(args) == 2 && args[0] == "--config" {
		path = args[1]
	}
	if len(args) == 1 && strings.HasPrefix(args[0], "--config=") {
		path = strings.TrimPrefix(args[0], "--config=")
	}
	if path == "" || strings.HasPrefix(path, "--") {
		return "", fail("usage", "Expected --config FILE")
	}
	return filepath.Abs(path)
}

// These values are supplied by the Local launcher in the engine's private
// environment. Full upstream files can contain them. Do not present them as
// effective user settings, or silently accept an attempt to set them.
func managedKey(key string) bool {
	switch key {
	case "proxyip", "rootcoordip", "querycoordip", "datacoordip", "querynodeip", "datanodeip", "streamingnodeip",
		"etcduseembed", "etcdconfigpath", "etcddatadir", "etcdendpoints", "etcdloglevel",
		"commonstoragetype", "mqtype", "woodpeckerstoragetype", "minioaddress", "minioport",
		"minioregion", "minioaccesskeyid", "miniosecretaccesskey", "miniobucketname",
		"localstoragepath", "rocksmqpath", "proxyaccessloglocalpath", "proxyinternalport",
		"rootcoordport", "querynodeport", "datanodeport", "streamingnodeport", "metricsport",
		"woodpeckerlogstoresegmentsyncpolicymaxinterval", "woodpeckerclientsegmentappendqueuesize",
		"woodpeckerlogstoresegmentsyncpolicymaxentries", "streamingwalwriteaheadbuffercapacity",
		"querynodemigratedatatimeout", "commonbuildindexthreadpoolratio", "querynodesegcoreinterimindexbuildparallelrate",
		"commongchelpermaximumgogc":
		return true
	}
	return false
}

// Incompatible transports break the CLI health check. A different storage
// namespace can make an existing instance look empty or break backup.
var localRequirements = map[string]string{
	"common.security.tlsMode": "0", "common.security.internaltlsEnabled": "false",
	"proxy.http.enabled": "true", "minio.useSSL": "false", "etcd.ssl.enabled": "false",
	"etcd.rootPath": "by-dev", "etcd.metaSubPath": "meta", "etcd.kvSubPath": "kv",
	"metastore.type": "etcd", "minio.rootPath": "files", "minio.useIAM": "false",
	"minio.useVirtualHost": "false", "minio.cloudProvider": "aws",
}

func (a install) launchSettings(explicit string) (*launchConfig, error) {
	path := explicit
	if path == "" {
		path = a.configPath()
	}
	data, err := readConfig(path, explicit == "")
	if err != nil {
		return nil, err
	}
	return a.checkSettings(path, data)
}

func (a install) checkSettings(path string, data []byte) (*launchConfig, error) {
	base := filepath.Join(a.release, "configs")
	if st, err := os.Stat(filepath.Join(base, "milvus.yaml")); err != nil || !st.Mode().IsRegular() || st.Size() == 0 {
		return nil, fail("invalid_install", "Missing or invalid Milvus configuration in %s", base)
	}
	legacyPath := filepath.Join(base, "user.yaml")
	legacy, err := readConfig(legacyPath, true)
	if err != nil {
		return nil, err
	}
	inputs, err := parseConfig(legacy)
	if err != nil {
		return nil, fail("invalid_config", "%s: %v", legacyPath, err)
	}
	selected, err := parseConfig(data)
	if err != nil {
		return nil, fail("invalid_config", "%s: %v", path, err)
	}
	for k, v := range selected {
		inputs[k] = v
	}
	cfg := &launchConfig{path: path, legacy: legacy, selected: data, params: inputs, level: "warn"}
	var ignored []string
	for k, v := range inputs {
		if managedKey(k) {
			ignored = append(ignored, v.name)
			delete(inputs, k)
		}
	}
	if len(ignored) > 0 {
		sort.Strings(ignored)
		cfg.warnings = append(cfg.warnings, "Local manages these settings and overrides their YAML values: "+strings.Join(ignored, ", "))
	}
	port, err := inputs.integer("proxy.port", 1, 65535)
	if err != nil {
		return nil, err
	}
	for _, key := range []string{"proxy.maxDimension", "proxy.maxFieldNum", "proxy.maxShardNum"} {
		if _, err = inputs.integer(key, 1, 1<<31-1); err != nil {
			return nil, err
		}
	}
	if v, ok := inputs["loglevel"]; ok {
		cfg.level = strings.ToLower(fmt.Sprint(v.value))
		switch cfg.level {
		case "trace", "debug", "info", "warn", "error", "panic", "fatal":
		default:
			return nil, fail("invalid_config", "Invalid log.level. Use trace, debug, info, warn, error, panic or fatal")
		}
	}
	for key, want := range localRequirements {
		if v, ok := inputs[paramKey(key)]; ok && fmt.Sprint(v.value) != want {
			return nil, fail("invalid_config", "Milvus Local requires %s to be %s", key, want)
		}
	}
	if v, ok := inputs["proxyhttpport"]; ok && v.value != nil && v.value != "" {
		return nil, fail("invalid_config", "Leave proxy.http.port empty. Local uses proxy.port for REST and SDK clients")
	}
	if v, ok := inputs["commonsecurityauthorizationenabled"]; ok {
		if _, err = strconv.ParseBool(fmt.Sprint(v.value)); err != nil {
			return nil, fail("invalid_config", "Set common.security.authorizationEnabled to true or false")
		}
	}
	cfg.authEnabled, cfg.authExplicit, err = requestedAuth()
	if err != nil {
		return nil, err
	}
	if pw, has := os.LookupEnv("COMMON_SECURITY_DEFAULTROOTPASSWORD"); has && pw == "" {
		return nil, fail("invalid_auth", "Empty default root password")
	}

	c, err := a.loadInstance()
	if err != nil {
		return nil, err
	}
	// Preserve the remembered port underneath YAML and one-shot overrides.
	if hint := os.Getenv("MILVUS_LOCAL_PORT"); hint == "" || hint == "auto" {
		if c.SavedPort != 0 {
			c.Port = c.SavedPort
		}
		c.SavedPort = 0
		if port != 0 && port != c.Port {
			c.SavedPort, c.Port = c.Port, port
		}
	} else {
		c.SavedPort = 0
	}
	if c.internalPort(c.Port) && os.Getenv("MILVUS_LOCAL_PORT") != "auto" {
		return nil, fail("port_unavailable", "Port %d is reserved by this instance", c.Port)
	}
	if cfg.authExplicit {
		c.RequireAuth = cfg.authEnabled
	} else {
		if v, ok := inputs["commonsecurityauthorizationenabled"]; ok {
			cfg.authEnabled, _ = strconv.ParseBool(fmt.Sprint(v.value))
		}
	}
	cfg.instance = c
	return cfg, nil
}

func (cfg *launchConfig) preflight(live *process) error {
	port := cfg.instance.Port
	if live.Port == port || os.Getenv("MILVUS_LOCAL_PORT") == "auto" {
		return nil
	}
	ln, err := net.Listen("tcp4", "127.0.0.1:"+strconv.Itoa(port))
	if err != nil {
		return fail("port_unavailable", "Port %d unavailable. The current server is still running", port)
	}
	return ln.Close()
}

func (c instance) internalPort(port int) bool {
	return port == c.S3 || port == c.Etcd || port == c.Peer
}

// Stage a complete, isolated directory before a restart. The old engine can
// still be reading its files at this point. Only the new engine sees this copy.
func (a install) stageConfig(cfg *launchConfig) error {
	base := filepath.Join(a.release, "configs")
	dir, err := os.MkdirTemp(a.run, ".config-")
	if err != nil {
		return err
	}
	defer func() {
		if cfg.dir == "" {
			os.RemoveAll(dir)
		}
	}()
	entries, err := os.ReadDir(base)
	if err != nil {
		return err
	}
	for _, entry := range entries {
		name := entry.Name()
		if name == "user.yaml" || name == "default.yaml" || name == "_test.yaml" {
			continue
		}
		if err := os.Symlink(filepath.Join(base, name), filepath.Join(dir, name)); err != nil {
			return err
		}
	}
	if err := os.WriteFile(filepath.Join(dir, "default.yaml"), cfg.legacy, 0600); err != nil {
		return err
	}
	if err := os.WriteFile(filepath.Join(dir, "user.yaml"), cfg.selected, 0600); err != nil {
		return err
	}
	cfg.dir = dir
	return nil
}
