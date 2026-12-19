package main

import (
	"archive/zip"
	"crypto/ed25519"
	"crypto/rand"
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"fmt"
	"io"
	"mime/multipart"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
)

// Only invoked after pack.sh has checked the same-run source archive.
// Ephemeral test key, never copied to the initramfs or output directory.
func TestFullUpload(t *testing.T) {
	pub, priv, err := ed25519.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	file, err := os.CreateTemp(t.TempDir(), "upload")
	if err != nil {
		t.Fatal(err)
	}
	defer file.Close()
	form := multipart.NewWriter(file)
	part, err := form.CreateFormFile("image", "fixture.zip")
	if err != nil {
		t.Fatal(err)
	}
	z := zip.NewWriter(part)
	sums := map[string]string{}
	for name, n := range sizes {
		f, e := os.Open(filepath.Join(os.Getenv("RECOVERY_FIXTURES"), name))
		if e != nil {
			t.Fatal(e)
		}
		defer f.Close()
		w, e := z.CreateHeader(&zip.FileHeader{Name: name, Method: zip.Store})
		if e != nil {
			t.Fatal(e)
		}
		h := sha256.New()
		if count, e := io.Copy(io.MultiWriter(w, h), f); e != nil || count != n {
			t.Fatalf("%s bytes=%d err=%v", name, count, e)
		}
		sums[name] = fmt.Sprintf("%x", h.Sum(nil))
	}
	meta, err := json.Marshal(map[string]any{"project": "taipeione.r76s.openwrt.v2", "device": "friendlyarm,nanopi-r76s", "layout": "r76s-gpt-v1", "kernel": "7.3.9", "scope": "RECOVERY", "sha256": sums})
	if err != nil {
		t.Fatal(err)
	}
	for name, b := range map[string][]byte{"metadata": meta, "signature": ed25519.Sign(priv, meta)} {
		w, e := z.Create(name)
		if e != nil {
			t.Fatal(e)
		}
		if _, e = w.Write(b); e != nil {
			t.Fatal(e)
		}
	}
	if err = z.Close(); err != nil {
		t.Fatal(err)
	}
	if err = form.Close(); err != nil {
		t.Fatal(err)
	}
	for _, mode := range []string{"keep", "clean"} {
		if _, err = file.Seek(0, 0); err != nil {
			t.Fatal(err)
		}
		req := httptest.NewRequest("POST", "https://"+addr+"/?mode="+mode, file)
		req.Header.Set("Content-Type", form.FormDataContentType())
		req.Header.Set("Origin", "https://"+addr)
		req.TLS = &tls.ConnectionState{PeerCertificates: []*x509.Certificate{{Raw: []byte("pin")}}}
		res := httptest.NewRecorder()
		serve(pub, []byte("pin"))(res, req)
		if res.Code != 200 {
			t.Fatalf("%s %d %s", mode, res.Code, res.Body.String())
		}
	}
}
