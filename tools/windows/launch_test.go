//go:build !portable

package main

import (
	"archive/zip"
	"os"
	"path/filepath"
	"testing"
	"time"
)

// Use the actual release payload. Never touch the active desktop profile.
func TestDesktopCache(t *testing.T) {
	exe := os.Getenv("MOONPALETTE_TEST_EXE")
	if exe == "" {
		t.Skip("set MOONPALETTE_TEST_EXE to the packaged Windows EXE")
	}
	cache := t.TempDir()
	for _, key := range []string{"LOCALAPPDATA", "HOME", "XDG_CACHE_HOME"} {
		t.Setenv(key, cache)
	}
	bundleID = "test-run"
	start := time.Now()
	root, err := appRoot(exe)
	if err != nil {
		t.Fatal(err)
	}
	t.Logf("first preparation %s", time.Since(start))
	if rel, err := filepath.Rel(cache, root); err != nil || !filepath.IsLocal(rel) {
		t.Fatal("expected a test-local cache")
	}
	payload, err := zip.OpenReader(exe)
	if err != nil {
		t.Fatal(err)
	}
	defer payload.Close()
	for _, entry := range payload.File {
		p := filepath.Join(filepath.Dir(root), filepath.FromSlash(entry.Name))
		info, err := os.Stat(p)
		if err != nil || uint64(info.Size()) != entry.UncompressedSize64 {
			t.Fatalf("incorrect extraction: %s", p)
		}
	}
	window := filepath.Join(root, "app", "runtime", "Lib", "site-packages", "PySide6", "Qt6Widgets.dll")
	before, err := os.Stat(window)
	if err != nil {
		t.Fatal(err)
	}
	for i := 0; i < 5; i++ {
		start = time.Now()
		if dir, err := appRoot(exe); err != nil || dir != root {
			t.Fatalf("cache reuse: %s %v", dir, err)
		}
		t.Logf("repeat preparation %s", time.Since(start))
	}
	terrain := filepath.Join(root, "data", "terrain", "relief.npz")
	texture := filepath.Join(root, "data", "textures", "lroc.npz")
	if err := os.Remove(terrain); err != nil {
		t.Fatal(err)
	}
	if err := os.Truncate(texture, 1); err != nil {
		t.Fatal(err)
	}
	if _, err := appRoot(exe); err != nil {
		t.Fatal(err)
	}
	for _, path := range []string{terrain, texture} {
		if info, err := os.Stat(path); err != nil || info.Size() <= 1 {
			t.Fatalf("cache repair: %s %v", path, err)
		}
	}
	after, err := os.Stat(window)
	if err != nil || !os.SameFile(before, after) || before.ModTime() != after.ModTime() {
		t.Fatal("the renderer was unnecessarily unpacked again")
	}
}
