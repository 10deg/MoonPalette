package main

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"syscall"
	"unsafe"
)

func run() error {
	self, err := os.Executable()
	if err != nil {
		return err
	}
	root, err := appRoot(self)
	if err != nil {
		return err
	}
	dir := filepath.Join(root, "app", "runtime")
	args := []string{"-B", "-X", "utf8", "-m", "moonpalette.desktop"}
	for _, arg := range os.Args[1:] {
		if path, err := filepath.Abs(arg); err == nil {
			if file, err := os.Stat(path); err == nil && file.Mode().IsRegular() {
				args = append(args, path)
			}
		}
	}
	cmd := exec.Command(filepath.Join(dir, "pythonw.exe"), args...)
	cmd.Env = append(os.Environ(),
		"MOONPALETTE_DESKTOP_DATA="+filepath.Join(root, "data"),
		"QT_PLUGIN_PATH="+filepath.Join(dir, "Lib", "site-packages", "PySide6", "plugins"),
		"QT_QPA_PLATFORM=windows",
		"QT_QPA_PLATFORM_PLUGIN_PATH="+filepath.Join(dir, "Lib", "site-packages", "PySide6", "plugins", "platforms"),
	)
	cmd.Dir = dir
	if err := cmd.Run(); err != nil {
		return fmt.Errorf("请确认程序、app 和 data 目录完整。%w", err)
	}
	return nil
}

func main() {
	if err := run(); err != nil {
		title, _ := syscall.UTF16PtrFromString("MoonPalette")
		message, _ := syscall.UTF16PtrFromString("启动失败。\n" + err.Error())
		syscall.NewLazyDLL("user32.dll").NewProc("MessageBoxW").Call(0, uintptr(unsafe.Pointer(message)), uintptr(unsafe.Pointer(title)), 0x10)
	}
}
