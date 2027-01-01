package main

import (
	"bytes"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"

	"gopkg.in/yaml.v3"
)

const maxConfigBytes = 4 << 20

func (a install) configPath() string { return filepath.Join(a.root, "config.yaml") }

// Keep the original bytes for the engine. A yaml.Node is used only for
// validation and targeted edits so comments and scalar styles survive set.
func readConfig(path string, optional bool) ([]byte, error) {
	f, err := os.OpenFile(path, os.O_RDONLY|syscall.O_NONBLOCK|syscall.O_NOFOLLOW, 0)
	if err != nil {
		if optional && errors.Is(err, os.ErrNotExist) {
			return nil, nil
		}
		return nil, fail("invalid_config", "Cannot open %s. Use a readable regular file", path)
	}
	defer f.Close()
	st, err := f.Stat()
	if err != nil || !st.Mode().IsRegular() {
		return nil, fail("invalid_config", "Expected a regular file at %s", path)
	}
	data, err := io.ReadAll(io.LimitReader(f, maxConfigBytes+1))
	if err != nil {
		return nil, err
	}
	if len(data) > maxConfigBytes {
		return nil, fail("invalid_config", "Configuration exceeds 4 MiB at %s", path)
	}
	return data, nil
}

func decodeConfig(data []byte) (*yaml.Node, error) {
	if len(data) > maxConfigBytes {
		return nil, fail("invalid_config", "Configuration exceeds 4 MiB")
	}
	d := yaml.NewDecoder(bytes.NewReader(data))
	var doc yaml.Node
	err := d.Decode(&doc)
	if errors.Is(err, io.EOF) {
		return &yaml.Node{Kind: yaml.MappingNode}, nil
	}
	// Parsing errors can include literal credentials. Never echo the input.
	if err != nil || len(doc.Content) != 1 || doc.Content[0].Kind != yaml.MappingNode {
		return nil, fail("invalid_config", "Expected a YAML mapping. Check syntax and indentation")
	}
	if !errors.Is(d.Decode(&yaml.Node{}), io.EOF) {
		return nil, fail("invalid_config", "Expected exactly one YAML document")
	}
	return doc.Content[0], nil
}

// Use the same equivalences as Milvus' parameter table. Knowhere keys
// are case-sensitive. Reject ambiguous dotted/nested spellings in one file.
func paramKey(s string) string {
	if strings.HasPrefix(s, "knowhere.") {
		return s
	}
	return paramSeparators.Replace(strings.ToLower(s))
}

var paramSeparators = strings.NewReplacer(".", "", "_", "", "/", "")

type parameter struct {
	name  string
	value any
}
type parameters map[string]parameter

func parseConfig(data []byte) (parameters, error) {
	n, err := decodeConfig(data)
	if err != nil {
		return nil, err
	}
	var raw map[string]any
	if n.Decode(&raw) != nil {
		return nil, fail("invalid_config", "Invalid YAML mapping, duplicate key or alias")
	}
	result := parameters{}
	var visit func(string, map[string]any, int) error
	visit = func(prefix string, m map[string]any, depth int) error {
		if depth > 64 {
			return fail("invalid_config", "Configuration nesting exceeds 64 levels")
		}
		for k, v := range m {
			if !validKey(k) {
				return fail("invalid_config", "Invalid YAML key below %q", prefix)
			}
			path := prefix + k
			switch t := v.(type) {
			case map[string]any:
				if err := visit(path+".", t, depth+1); err != nil {
					return err
				}
			case map[any]any:
				return fail("invalid_config", "Use string mapping keys below %s", path)
			default:
				key := paramKey(path)
				if _, ok := result[key]; ok {
					return fail("invalid_config", "Duplicate parameter %s", path)
				}
				result[key] = parameter{path, v}
			}
		}
		return nil
	}
	return result, visit("", raw, 0)
}

func validKey(key string) bool {
	for _, part := range strings.Split(key, ".") {
		if part == "" || strings.TrimSpace(part) != part || strings.ContainsAny(part, "\r\n\t\x00") {
			return false
		}
	}
	return paramKey(key) != ""
}

// A scalar set must not destroy a section. Retain the user's spelling and
// reject ambiguous edits instead of introducing a second form of a key.
func changeSetting(data []byte, key, value string) ([]byte, error) {
	if !validKey(key) || !strings.Contains(key, ".") {
		return nil, fail("usage", "Use a dotted Milvus key such as log.level")
	}
	if managedKey(paramKey(key)) {
		return nil, fail("managed_config", "%s is managed by Milvus Local", key)
	}
	root, err := decodeConfig(data)
	if err != nil {
		return nil, err
	}
	var val yaml.Node
	d := yaml.NewDecoder(strings.NewReader(value))
	if d.Decode(&val) != nil || len(val.Content) != 1 || !errors.Is(d.Decode(&yaml.Node{}), io.EOF) {
		return nil, fail("invalid_config", "Expected a single YAML value for %s", key)
	}
	replacement := val.Content[0]
	if replacement.Kind != yaml.ScalarNode && replacement.Kind != yaml.SequenceNode {
		return nil, fail("invalid_config", "Use a scalar or list for %s", key)
	}
	current := root
	for {
		if current.Kind != yaml.MappingNode {
			return nil, fail("invalid_config", "Cannot set a child of a scalar or alias")
		}
		part, tail, _ := strings.Cut(key, ".")
		var found *yaml.Node
		for i := 0; i < len(current.Content); i += 2 {
			name := current.Content[i].Value
			if name == key || name == part {
				found = current.Content[i+1]
				if name == key {
					tail = ""
				}
				break
			}
		}
		if found == nil {
			found = &yaml.Node{Kind: yaml.MappingNode}
			current.Content = append(current.Content, &yaml.Node{Kind: yaml.ScalarNode, Tag: "!!str", Value: part}, found)
		} else if tail == "" {
			if found.Kind == yaml.MappingNode || found.Anchor != "" {
				return nil, fail("invalid_config", "Use config edit to change a section or an anchor")
			}
			replacement.HeadComment, replacement.LineComment, replacement.FootComment = found.HeadComment, found.LineComment, found.FootComment
		}
		if tail == "" {
			*found = *replacement
			break
		}
		current, key = found, tail
	}
	var out bytes.Buffer
	enc := yaml.NewEncoder(&out)
	enc.SetIndent(2)
	if err := enc.Encode(root); err != nil {
		return nil, fail("invalid_config", "Cannot encode this YAML edit")
	}
	if err := enc.Close(); err != nil {
		return nil, err
	}
	return out.Bytes(), nil
}

func (p parameters) integer(key string, min, max int) (int, error) {
	val, present := p[paramKey(key)]
	if !present {
		return 0, nil
	}
	v, err := strconv.Atoi(fmt.Sprint(val.value))
	if err != nil || v < min || v > max {
		return 0, fail("invalid_config", "%s must be an integer between %d and %d", key, min, max)
	}
	return v, nil
}
