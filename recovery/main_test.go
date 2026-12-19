package main

import (
	"archive/zip"
	"bytes"
	"crypto/ed25519"
	"crypto/rand"
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"fmt"
	"net/http/httptest"
	"testing"
)

func TestPair(t *testing.T) {
	pub, priv, _ := ed25519.GenerateKey(rand.Reader)
	old := sizes
	defer func() { sizes = old }()
	sizes = map[string]int64{"boot.img": 8192, "rootfs.img": 8192}
	for _, bad := range []string{"", "signature", "hash", "device", "project", "legacy", "lab", "fs", "missing"} {
		t.Run("pair-"+bad, func(t *testing.T) {
			var b bytes.Buffer
			z := zip.NewWriter(&b)
			put := func(name string, data []byte) {
				f, e := z.Create(name)
				if e != nil {
					t.Fatal(e)
				}
				if _, e = f.Write(data); e != nil {
					t.Fatal(e)
				}
			}
			sums := map[string]string{}
			for name := range sizes {
				data := make([]byte, 8192)
				if name == "rootfs.img" {
					copy(data, "hsqs")
				} else {
					copy(data[1080:], []byte{83, 239})
				}
				if bad == "fs" {
					clear(data)
				}
				sums[name] = fmt.Sprintf("%x", sha256.Sum256(data))
				if bad == "hash" {
					data[5000]++
				}
				if bad != "missing" {
					put(name, data)
				}
			}
			m := map[string]any{"project": "taipeione.r76s.openwrt.v2", "device": "friendlyarm,nanopi-r76s", "layout": "r76s-gpt-v1", "kernel": "7.3.9", "scope": "RECOVERY", "sha256": sums}
			if bad == "project" {
				m["project"] = "legacy"
			}
			if bad == "legacy" {
				m["kernel"] = "6.12.112"
			}
			if bad == "device" {
				m["device"] = "other"
			}
			if bad == "lab" {
				m["scope"] = "LAB_ONLY"
			}
			meta, _ := json.Marshal(m)
			sig := ed25519.Sign(priv, meta)
			if bad == "signature" {
				sig[0]++
			}
			put("metadata", meta)
			put("signature", sig)
			if e := z.Close(); e != nil {
				t.Fatal(e)
			}
			if valid(bytes.NewReader(b.Bytes()), int64(b.Len()), pub) != (bad == "") {
				t.Fatal("verification result")
			}
		})
	}
}

func TestAccess(t *testing.T) {
	for _, c := range []struct {
		method, client, origin string
		want                   int
	}{
		{"GET", "", "", 403}, {"GET", "other", "", 403}, {"GET", "pin", "", 200},
		{"POST", "pin", "https://evil.invalid", 403}, {"POST", "pin", "https://" + addr, 400},
	} {
		r := httptest.NewRequest(c.method, "https://"+addr+"/?mode=keep", nil)
		r.TLS = &tls.ConnectionState{PeerCertificates: []*x509.Certificate{{Raw: []byte(c.client)}}}
		r.Header.Set("Origin", c.origin)
		w := httptest.NewRecorder()
		serve(nil, []byte("pin"))(w, r)
		if w.Code != c.want {
			t.Errorf("got %d want %d", w.Code, c.want)
		}
	}
}
