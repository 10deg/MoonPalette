//go:build !portable

package main

import (
	"archive/zip"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"sync"
)

// The packager derives this from the actual bundle, even for two builds with
// the same application version. A running version is never overwritten.
var bundleID string

func restore(file *zip.File, root string) error {
	if !fs.ValidPath(file.Name) || !filepath.IsLocal(file.Name) || !file.Mode().IsRegular() {
		return fmt.Errorf("无效的程序文件 %q", file.Name)
	}
	dest := filepath.Join(root, filepath.FromSlash(file.Name))
	// Read only the ZIP index and file metadata on subsequent starts. A missing
	// or truncated file is repaired independently of the rest of the bundle.
	if info, err := os.Lstat(dest); err == nil && info.Mode().IsRegular() && uint64(info.Size()) == file.UncompressedSize64 {
		return nil
	}
	dir := filepath.Dir(dest)
	if err := os.MkdirAll(dir, 0700); err != nil {
		return err
	}
	input, err := file.Open()
	if err != nil {
		return err
	}
	defer input.Close()
	out, err := os.CreateTemp(dir, ".writing-")
	if err != nil {
		return err
	}
	defer os.Remove(out.Name())
	// Reading to EOF verifies the CRC. Publish only a complete file, so an
	// interrupted first launch or two simultaneous launches are safe.
	_, err = io.Copy(out, input)
	if err = errors.Join(err, out.Close()); err != nil {
		return err
	}
	if err = os.Rename(out.Name(), dest); err != nil {
		if info, e := os.Lstat(dest); e == nil && info.Mode().IsRegular() && uint64(info.Size()) == file.UncompressedSize64 {
			return nil
		}
	}
	return err
}

func appRoot(exe string) (string, error) {
	if bundleID == "" {
		return "", errors.New("缺少程序版本标识")
	}
	cache, err := os.UserCacheDir()
	if err != nil {
		return "", err
	}
	root := filepath.Join(cache, "MoonPalette", "bundles", bundleID)
	bundle, err := zip.OpenReader(exe)
	if err != nil {
		return "", fmt.Errorf("无法读取内置组件，请检查 EXE 是否完整。%w", err)
	}
	defer bundle.Close()
	// Decompress the large independent binaries in parallel on a cold start.
	var wg sync.WaitGroup
	var failures [4]error
	for i := range failures {
		wg.Add(1)
		go func(worker int) {
			defer wg.Done()
			for j := worker; j < len(bundle.File); j += len(failures) {
				if err := restore(bundle.File[j], root); err != nil {
					failures[worker] = fmt.Errorf("无法准备 %s。%w", bundle.File[j].Name, err)
					return
				}
			}
		}(i)
	}
	wg.Wait()
	return filepath.Join(root, "MoonPalette"), errors.Join(failures[:]...)
}
