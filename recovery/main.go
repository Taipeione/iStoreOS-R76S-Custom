// R76S RAM recovery. There is deliberately no block-device writer.
package main

import (
	"archive/zip"
	"bytes"
	"crypto/ed25519"
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"encoding/json"
	"encoding/pem"
	"fmt"
	"io"
	"log"
	"net/http"
	"os"
	"time"
)

const addr = "192.168.50.1"
const limit = 560 << 20

var sizes = map[string]int64{"boot.img": 32 << 20, "rootfs.img": 512 << 20}
var busy = make(chan struct{}, 1)

func valid(r io.ReaderAt, n int64, key ed25519.PublicKey) bool {
	z, e := zip.NewReader(r, n)
	if e != nil || len(z.File) != 4 {
		return false
	}
	files := map[string]*zip.File{}
	for _, f := range z.File {
		if files[f.Name] != nil || !f.Mode().IsRegular() {
			return false
		}
		files[f.Name] = f
	}
	read := func(name string, max int64) []byte {
		f := files[name]
		if f == nil || f.UncompressedSize64 > uint64(max) {
			return nil
		}
		s, err := f.Open()
		if err != nil {
			return nil
		}
		defer s.Close()
		b, err := io.ReadAll(io.LimitReader(s, max+1))
		if err != nil || int64(len(b)) > max {
			return nil
		}
		return b
	}
	m := read("metadata", 4096)
	if !ed25519.Verify(key, m, read("signature", 64)) {
		return false
	}
	var info struct {
		Device, Layout, Kernel, Scope, Project string
		SHA256                                 map[string]string
	}
	d := json.NewDecoder(bytes.NewReader(m))
	d.DisallowUnknownFields()
	if d.Decode(&info) != nil || d.Decode(new(any)) != io.EOF || info.Project != "taipeione.r76s.openwrt.v2" || info.Device != "friendlyarm,nanopi-r76s" || info.Layout != "r76s-gpt-v1" || info.Kernel != "7.3.9" || info.Scope != "RECOVERY" || len(info.SHA256) != 2 {
		return false
	}
	for name, size := range sizes {
		f := files[name]
		if f == nil || f.UncompressedSize64 != uint64(size) {
			return false
		}
		s, err := f.Open()
		if err != nil {
			return false
		}
		defer s.Close()
		header := make([]byte, 4096)
		if _, err = io.ReadFull(s, header); err != nil {
			return false
		}
		if name == "boot.img" && !bytes.Equal(header[1080:1082], []byte{83, 239}) || name == "rootfs.img" && string(header[:4]) != "hsqs" {
			return false
		}
		h := sha256.New()
		h.Write(header)
		count, err := io.Copy(h, io.LimitReader(s, size-4096+1))
		if err != nil || count != size-4096 || fmt.Sprintf("%x", h.Sum(nil)) != info.SHA256[name] {
			return false
		}
	}
	return true
}

func serve(key ed25519.PublicKey, client []byte) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("Content-Security-Policy", "default-src 'none'; form-action 'self'; frame-ancestors 'none'")
		if r.Host != addr || r.TLS == nil || len(r.TLS.PeerCertificates) == 0 || !bytes.Equal(r.TLS.PeerCertificates[0].Raw, client) || len(client) == 0 {
			http.Error(w, "denied", 403)
			return
		}
		if r.URL.Path != "/" {
			http.NotFound(w, r)
			return
		}
		if r.Method == "GET" {
			w.Header().Set("Content-Type", "text/html; charset=utf-8")
			fmt.Fprint(w, `<!doctype html><meta charset=utf-8><h1>R76S-V2.0.0 Recovery</h1>仅校验签名与镜像，不写入设备，不更改配置。
   <form method=post enctype=multipart/form-data><input type=file name=image required>
   <button formaction="/?mode=keep">保留配置预检</button><button formaction="/?mode=clean">出厂重置预检</button></form>`)
			return
		}
		mode := r.URL.Query().Get("mode")
		if r.Method != "POST" || r.Header.Get("Origin") != "https://"+addr || (mode != "keep" && mode != "clean") {
			http.Error(w, "denied", 403)
			return
		}
		select {
		case busy <- struct{}{}:
			defer func() { <-busy }()
		default:
			http.Error(w, "busy", 409)
			return
		}
		log.Print("checking ", mode)
		ok := false
		defer func() { log.Printf("mode=%s verified=%v write=disabled", mode, ok) }()
		r.Body = http.MaxBytesReader(w, r.Body, limit)
		if err := r.ParseMultipartForm(1 << 20); err != nil {
			http.Error(w, "invalid upload", 400)
			return
		}
		defer r.MultipartForm.RemoveAll()
		f, h, err := r.FormFile("image")
		if err != nil {
			http.Error(w, "missing image", 400)
			return
		}
		defer f.Close()
		if !valid(f, h.Size, key) {
			http.Error(w, "invalid firmware", 422)
			return
		}
		ok = true
		fmt.Fprintf(w, "Signature and payloads verified. Plan: %s. No changes applied.", mode)
	}
}

func load(path string) []byte {
	data, e := os.ReadFile(path)
	if e != nil {
		log.Fatal(e)
	}
	b, _ := pem.Decode(data)
	if b == nil {
		log.Fatal("invalid PEM")
	}
	return b.Bytes
}

func main() {
	pub, e := x509.ParsePKIXPublicKey(load("/ota-public.pem"))
	if e != nil {
		log.Fatal(e)
	}
	cert, e := x509.ParseCertificate(load("/client.pem"))
	if e != nil {
		log.Fatal(e)
	}
	server := http.Server{Addr: addr + ":443", Handler: serve(pub.(ed25519.PublicKey), cert.Raw),
		ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 5 * time.Minute, WriteTimeout: 6 * time.Minute, IdleTimeout: 15 * time.Second,
		TLSConfig: &tls.Config{MinVersion: tls.VersionTLS13, ClientAuth: tls.RequireAnyClientCert,
			VerifyConnection: func(c tls.ConnectionState) error {
				if len(c.PeerCertificates) != 1 || !bytes.Equal(c.PeerCertificates[0].Raw, cert.Raw) {
					return fmt.Errorf("client pin mismatch")
				}
				return nil
			}}}
	log.Fatal(server.ListenAndServeTLS("/server.pem", "/server.key"))
}
