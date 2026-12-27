//go:build portable

package main

import "path/filepath"

// The portable ZIP has already been extracted by the user.
func appRoot(exe string) (string, error) {
	return filepath.Dir(exe), nil
}
