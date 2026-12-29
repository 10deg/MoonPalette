// AppKit owns the event loop. All changes to the shared workspace and all
// drawing happen on the main thread, including replies from the image worker.
namespace mp {
void View::timer(int type, int ms) {
    auto &slot = type == 1 ? repaintTimer : type == 2 ? bandTimer : toastTimer;
    [slot invalidate];
    slot = nil;
    if (ms) {
        slot = [NSTimer timerWithTimeInterval:ms / 1000. repeats:NO block:^(NSTimer *) {
            try {
                tick(type);
            } catch (const std::exception &e) {
                say(errorText(e));
            }
        }];
        [NSRunLoop.mainRunLoop addTimer:slot forMode:NSRunLoopCommonModes];
    }
}
bool View::ask(const wchar_t *message, bool cancelDefault) {
    NSAlert *alert = [NSAlert new];
    alert.messageText = nativeString(message);
    [alert addButtonWithTitle:cancelDefault ? @"取消" : @"确定"];
    [alert addButtonWithTitle:cancelDefault ? @"确定" : @"取消"];
    return [alert runModal] == (cancelDefault ? NSAlertSecondButtonReturn : NSAlertFirstButtonReturn);
}
void View::finishEdit(bool accept) {
    if (!editBox)
        return;
    NSTextField *field = editBox;
    editBox = nil;
    field.delegate = nil;
    [win.window makeFirstResponder:win];
    [field removeFromSuperview];
    auto fn = std::move(onEdit);
    redraw();
    if (accept)
        fn(wide(field.stringValue.UTF8String).substr(0, 290));
}
void View::edit(RECT r, const wstring &value, std::function<void(wstring)> fn) {
    finishEdit(true);
    onEdit = std::move(fn);
    editBox = [NSTextField textFieldWithString:nativeString(value)];
    editBox.frame = bounds(r);
    editBox.font = font(12);
    editBox.alignment = NSTextAlignmentCenter;
    editBox.usesSingleLineMode = YES;
    editBox.textColor = color(entryText);
    editBox.backgroundColor = color(sheet);
    editBox.delegate = (id<NSTextFieldDelegate>)win;
    [win addSubview:editBox];
    [win.window makeFirstResponder:editBox];
    [editBox selectText:nil];
}
vector<Path> View::pickFiles(bool exporting, const wstring &ext, wstring stem, bool many,
                             const wchar_t *caption) {
    NSSavePanel *panel = exporting ? [NSSavePanel savePanel] : [NSOpenPanel openPanel];
    if (caption)
        panel.message = nativeString(caption);
    if (ext.empty())
        panel.allowedContentTypes = @[UTTypeTIFF, UTTypePNG, UTTypeJPEG];
    else {
        UTType *type = [UTType typeWithFilenameExtension:nativeString(ext)];
        if (type)
            panel.allowedContentTypes = @[type];
    }
    if (exporting) {
        panel.nameFieldStringValue = nativeString(stem + L"." + ext);
        panel.extensionHidden = NO;
    } else {
        NSOpenPanel *open = (NSOpenPanel *)panel;
        open.allowsMultipleSelection = many;
        open.canChooseDirectories = NO;
    }
    if ([panel runModal] != NSModalResponseOK)
        return {};
    vector<Path> files;
    for (NSURL *url in (exporting ? @[panel.URL] : [(NSOpenPanel *)panel URLs]))
        files.emplace_back(url.fileSystemRepresentation);
    return files;
}
void View::captureImage() {
    if (!capturing)
        return;
    cv::Mat pixels(pixelH, pixelW, CV_8UC4);
    CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    dc = CGBitmapContextCreate(pixels.data, pixelW, pixelH, 8, pixels.step[0], space,
        CGBitmapInfo(kCGBitmapByteOrder32Little) | kCGImageAlphaPremultipliedFirst);
    CGColorSpaceRelease(space);
    [NSGraphicsContext saveGraphicsState];
    try {
        if (!dc)
            throw std::runtime_error("capture");
        CGContextTranslateCTM(dc, 0, pixelH);
        CGContextScaleCTM(dc, backingScale(), -backingScale());
        NSGraphicsContext.currentContext = [NSGraphicsContext graphicsContextWithCGContext:dc flipped:YES];
        paint();
        CGContextFlush(dc);
        cv::Mat rgb;
        cv::cvtColor(pixels, rgb, cv::COLOR_BGRA2BGR);
        Bytes png;
        cv::imencode(".png", rgb, png);
        save(shot, png, false);
    } catch (const std::exception &e) {
        fprintf(stderr, "capture: %s\n", e.what());
        quitCode = 2;
    }
    capturing = false;
    [NSGraphicsContext restoreGraphicsState];
    if (dc)
        CGContextRelease(dc);
    dc = nullptr;
    if (busy)
        cancelWorker();
    else
        CFRunLoopStop(CFRunLoopGetMain());
}
} // namespace mp

@interface MPWorkspace : NSView <NSApplicationDelegate, NSWindowDelegate, NSTextFieldDelegate> {
    mp::View *_view;
    NSTrackingArea *_tracking;
    NSTimer *_hover;
    CGFloat _scroll;
}
- (instancetype)initWithView:(mp::View *)view;
@end

@implementation MPWorkspace
- (instancetype)initWithView:(mp::View *)view {
    self = [super initWithFrame:NSMakeRect(0, 0, view->w, view->h)];
    if (self) {
        _view = view;
        [self registerForDraggedTypes:@[NSPasteboardTypeFileURL]];
        self.wantsLayer = YES;
    }
    return self;
}
- (BOOL)isFlipped { return YES; }
- (BOOL)isOpaque { return YES; }
- (BOOL)acceptsFirstResponder { return YES; }
- (void)drawRect:(NSRect)dirtyRect {
    auto &v = *_view;
    if (!v.shot.empty() || v.closing)
        return;
    mp::screenDpi = int(std::lround(self.window.backingScaleFactor * 96));
    v.w = int(self.bounds.size.width);
    v.h = int(self.bounds.size.height);
    v.pixelW = mp::physical(v.w);
    v.pixelH = mp::physical(v.h);
    v.dc = NSGraphicsContext.currentContext.CGContext;
    try {
        v.paint();
    } catch (const std::exception &e) {
        fprintf(stderr, "MoonPalette: %s\n", e.what());
    }
    v.dc = nullptr;
}
- (void)windowWillStartLiveResize:(NSNotification *)note {
    _view->finishEdit(false);
    _view->menuItems.clear();
}
- (void)windowDidResize:(NSNotification *)note { self.needsDisplay = YES; }
- (void)viewDidChangeBackingProperties { self.needsDisplay = YES; }
- (void)updateTrackingAreas {
    [super updateTrackingAreas];
    if (_tracking)
        [self removeTrackingArea:_tracking];
    _tracking = [[NSTrackingArea alloc] initWithRect:NSZeroRect
        options:NSTrackingActiveInKeyWindow | NSTrackingInVisibleRect |
                NSTrackingMouseEnteredAndExited | NSTrackingMouseMoved
        owner:self userInfo:nil];
    [self addTrackingArea:_tracking];
}
- (void)performAction:(const mp::Action &)action {
    try {
        action();
    } catch (const std::exception &e) {
        _view->say(mp::errorText(e));
    }
}
- (NSPoint)location:(NSEvent *)event {
    return [self convertPoint:event.locationInWindow fromView:nil];
}
- (void)mouseDown:(NSEvent *)event {
    [_hover invalidate];
    if (event.modifierFlags & NSEventModifierFlagControl) {
        [self rightMouseDown:event];
        return;
    }
    auto p = [self location:event];
    [self performAction:[&] { _view->down(p.x, p.y, event.clickCount == 2); }];
}
- (void)mouseUp:(NSEvent *)event {
    [self performAction:[&] { _view->up(); }];
}
- (void)rightMouseDown:(NSEvent *)event {
    auto p = [self location:event];
    [self performAction:[&] {
        _view->finishEdit(true);
        _view->rightClick(p.x, p.y);
    }];
}
- (void)mouseDragged:(NSEvent *)event { [self mouseMoved:event]; }
- (void)mouseMoved:(NSEvent *)event {
    auto p = [self location:event];
    auto &v = *_view;
    if (int(p.x) == v.mx && int(p.y) == v.my)
        return;
    v.mx = p.x;
    v.my = p.y;
    v.hover = false;
    [_hover invalidate];
    if (v.drag) {
        [self performAction:[&] { v.drag(v.mx, v.my); }];
    } else {
        _hover = [NSTimer scheduledTimerWithTimeInterval:.54 repeats:NO block:^(NSTimer *) {
            self->_view->hover = true;
            self.needsDisplay = YES;
        }];
    }
    self.needsDisplay = YES;
}
- (void)mouseExited:(NSEvent *)event {
    [_hover invalidate];
    _view->hover = false;
    _view->mx = _view->my = -1;
    self.needsDisplay = YES;
}
- (void)scrollWheel:(NSEvent *)event {
    auto p = [self location:event];
    CGFloat delta = event.scrollingDeltaY;
    if (!delta)
        return;
    if (event.phase == NSEventPhaseBegan)
        _scroll = 0;
    _scroll += event.hasPreciseScrollingDeltas ? delta / 46. : (delta > 0 ? 1 : -1);
    int steps = int(_scroll);
    _scroll -= steps;
    if (steps)
        [self performAction:[&] { _view->wheelInput(p.x, p.y, std::clamp(steps, -4, 4)); }];
}
- (void)magnifyWithEvent:(NSEvent *)event {
    auto p = [self location:event];
    if (!_view->busy && _view->loaded() && _view->page == mp::Page::None && p.x < _view->left)
        _view->magnify(std::max(.1, 1 + event.magnification), p.x, p.y);
}
- (void)keyDown:(NSEvent *)event {
    NSString *chars = event.charactersIgnoringModifiers.uppercaseString;
    if (!chars.length)
        return;
    int key = [chars characterAtIndex:0];
    switch (key) {
        case NSLeftArrowFunctionKey: key = mp::VK_LEFT; break;
        case NSUpArrowFunctionKey: key = mp::VK_UP; break;
        case NSRightArrowFunctionKey: key = mp::VK_RIGHT; break;
        case NSDownArrowFunctionKey: key = mp::VK_DOWN; break;
        case NSDeleteFunctionKey: key = mp::VK_DELETE; break;
        case NSEnterCharacter: key = mp::VK_RETURN; break;
    }
    [self performAction:[&] {
        _view->key(key, event.modifierFlags & NSEventModifierFlagCommand,
                   event.modifierFlags & NSEventModifierFlagShift);
    }];
}
- (void)keyUp:(NSEvent *)event {
    if ([event.charactersIgnoringModifiers isEqualToString:@" "]) {
        _view->space = false;
        self.needsDisplay = YES;
    }
}
- (void)windowDidResignKey:(NSNotification *)note {
    _view->space = false;
    self.needsDisplay = YES;
}
- (BOOL)control:(NSControl *)control textView:(NSTextView *)textView
                        doCommandBySelector:(SEL)command {
    bool cancel = command == @selector(cancelOperation:);
    if (!cancel && command != @selector(insertNewline:) && command != @selector(insertTab:))
        return NO;
    [self performAction:[&] { _view->finishEdit(!cancel); }];
    return YES;
}
- (BOOL)openPaths:(const std::vector<mp::Path> &)files append:(BOOL)append {
    if (_view->busy || (_view->page != mp::Page::None && _view->page != mp::Page::Bands) ||
        files.empty() || !_view->shot.empty())
        return NO;
    try {
        _view->finishEdit(true);
        _view->menuItems.clear();
        _view->import(files, append);
        [self.window makeKeyAndOrderFront:nil];
        return YES;
    } catch (const std::exception &e) {
        _view->say(mp::errorText(e));
        return NO;
    }
}
- (NSDragOperation)draggingEntered:(id<NSDraggingInfo>)sender {
    return !_view->busy && (_view->page == mp::Page::None || _view->page == mp::Page::Bands)
               ? NSDragOperationCopy : NSDragOperationNone;
}
- (BOOL)performDragOperation:(id<NSDraggingInfo>)sender {
    std::vector<mp::Path> files;
    for (NSURL *url in [sender.draggingPasteboard readObjectsForClasses:@[NSURL.class]
                            options:@{NSPasteboardURLReadingFileURLsOnlyKey:@YES}])
        files.emplace_back(url.fileSystemRepresentation);
    return [self openPaths:files append:(NSEvent.modifierFlags & NSEventModifierFlagCommand) != 0];
}
- (void)application:(NSApplication *)app openFiles:(NSArray<NSString *> *)names {
    std::vector<mp::Path> files;
    for (NSString *name in names)
        files.emplace_back(name.fileSystemRepresentation);
    [app replyToOpenOrPrint:[self openPaths:files append:NO]
        ? NSApplicationDelegateReplySuccess : NSApplicationDelegateReplyCancel];
}
- (void)command:(NSMenuItem *)sender {
    [self performAction:[&] {
        _view->finishEdit(true);
        if (sender.tag == 0) {
            if (!_view->busy && _view->page == mp::Page::None)
                _view->dialog(mp::Page::About);
        } else {
            _view->key(int(sender.tag), true, sender.keyEquivalentModifierMask & NSEventModifierFlagShift);
        }
    }];
}
- (void)undo:(id)sender { [self performAction:[&] { _view->key('Z', true, false); }]; }
- (void)redo:(id)sender { [self performAction:[&] { _view->key('Z', true, true); }]; }
- (void)installMenu {
    NSMenu *bar = [NSMenu new];
    auto menu = [&](NSString *title) {
        NSMenuItem *item = [bar addItemWithTitle:title action:nil keyEquivalent:@""];
        item.submenu = [[NSMenu alloc] initWithTitle:title];
        return item.submenu;
    };
    auto command = [&](NSMenu *menu, NSString *title, NSString *key, int code, bool shift = false) {
        auto item = [menu addItemWithTitle:title action:@selector(command:) keyEquivalent:key];
        item.target = self;
        item.tag = code;
        if (shift)
            item.keyEquivalentModifierMask = NSEventModifierFlagCommand | NSEventModifierFlagShift;
    };
    NSMenu *app = menu(@"MoonPalette");
    command(app, @"关于 MoonPalette", @"", 0);
    [app addItem:NSMenuItem.separatorItem];
    [app addItemWithTitle:@"隐藏 MoonPalette" action:@selector(hide:) keyEquivalent:@"h"];
    [app addItemWithTitle:@"退出 MoonPalette" action:@selector(terminate:) keyEquivalent:@"q"];
    NSMenu *file = menu(@"文件");
    command(file, @"导入照片…", @"o", 'O');
    command(file, @"追加照片…", @"o", 'O', true);
    command(file, @"照片与处理信息", @"i", 'I');
    command(file, @"导出…", @"s", 'S');
    [file addItemWithTitle:@"关闭窗口" action:@selector(performClose:) keyEquivalent:@"w"];
    NSMenu *edit = menu(@"编辑");
    [edit addItemWithTitle:@"撤销" action:@selector(undo:) keyEquivalent:@"z"];
    auto redo = [edit addItemWithTitle:@"重做" action:@selector(redo:) keyEquivalent:@"z"];
    redo.keyEquivalentModifierMask = NSEventModifierFlagCommand | NSEventModifierFlagShift;
    [edit addItem:NSMenuItem.separatorItem];
    [edit addItemWithTitle:@"剪切" action:@selector(cut:) keyEquivalent:@"x"];
    [edit addItemWithTitle:@"复制" action:@selector(copy:) keyEquivalent:@"c"];
    [edit addItemWithTitle:@"粘贴" action:@selector(paste:) keyEquivalent:@"v"];
    [edit addItemWithTitle:@"全选" action:@selector(selectAll:) keyEquivalent:@"a"];
    NSMenu *view = menu(@"显示");
    command(view, @"适合画布", @"0", '0');
    command(view, @"实际尺寸", @"1", '1');
    [NSApp setMainMenu:bar];
}
- (BOOL)windowShouldClose:(NSWindow *)window {
    [NSApp terminate:nil];
    return NO;
}
- (NSApplicationTerminateReply)applicationShouldTerminate:(NSApplication *)app {
    _view->preferences(true);
    [_hover invalidate];
    _view->timer(1);
    _view->timer(2);
    _view->timer(7);
    if (!_view->busy)
        return NSTerminateNow;
    _view->cancelWorker();
    [self.window orderOut:nil];
    return NSTerminateLater;
}
@end

namespace mp {
int window(Path home, Path file, Path capture, wstring scenario) {
    [NSApplication sharedApplication];
    View view;
    view.initialize(home, capture, scenario);
    auto support = [NSFileManager.defaultManager URLsForDirectory:NSApplicationSupportDirectory
                                                       inDomains:NSUserDomainMask].firstObject;
    if (support)
        view.storage = Path(support.fileSystemRepresentation) / "MoonPalette";
    view.preferences(false);
    MPWorkspace *workspace = [[MPWorkspace alloc] initWithView:&view];
    view.win = workspace;
    NSApp.delegate = workspace;
    NSWindow *window = nil;
    if (capture.empty()) {
        [NSApp setActivationPolicy:NSApplicationActivationPolicyRegular];
        [workspace installMenu];
        auto style = NSWindowStyleMaskTitled | NSWindowStyleMaskClosable |
                     NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable;
        auto screen = [NSWindow contentRectForFrameRect:NSScreen.mainScreen.visibleFrame styleMask:style];
        NSRect frame = NSMakeRect(0, 0, std::min(1536., screen.size.width),
                                  std::min(940., screen.size.height));
        window = [[NSWindow alloc] initWithContentRect:frame styleMask:style
                                               backing:NSBackingStoreBuffered defer:NO];
        window.title = nativeString(title);
        window.appearance = [NSAppearance appearanceNamed:NSAppearanceNameDarkAqua];
        window.contentMinSize = NSMakeSize(720, 480);
        window.contentView = workspace;
        window.delegate = workspace;
        window.acceptsMouseMovedEvents = YES;
        window.releasedWhenClosed = NO;
        [window center];
        [window makeFirstResponder:workspace];
        [window makeKeyAndOrderFront:nil];
        [NSApp activateIgnoringOtherApps:YES];
    } else {
        [NSApp setActivationPolicy:NSApplicationActivationPolicyProhibited];
        screenDpi = scenario == L"dpi125" ? 120 : scenario == L"dpi150" ? 144
                  : scenario == L"dpi200" ? 192 : 96;
        view.w = scenario == L"small" ? 720 : scenario == L"narrow" ? 960 : 1536;
        view.h = scenario == L"small" ? 480 : scenario == L"narrow" ? 754 : 940;
        view.pixelW = physical(view.w);
        view.pixelH = physical(view.h);
    }
    if (!file.empty())
        view.import({file});
    // A hidden capture has no NSEvents to wake -[NSApplication run].
    // Pump the main queue until the worker and offscreen render complete.
    if (!capture.empty())
        CFRunLoopRun();
    else
        [NSApp run];
    view.timer(1);
    view.timer(2);
    view.timer(7);
    NSApp.delegate = nil;
    window.delegate = nil;
    return view.quitCode;
}
} // namespace mp
