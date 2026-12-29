// Included by window.cpp inside namespace mp. AppKit lays out in points.
// The shared photo resampler and icon cache work in backing pixels.
static double backingScale() { return screenDpi / 96.; }
static NSRect bounds(RECT r) {
    return NSMakeRect(r.left, r.top, r.right - r.left, r.bottom - r.top);
}
static NSString *nativeString(const wstring &s) {
    return [[NSString alloc] initWithBytes:s.data() length:s.size() * sizeof(wchar_t)
                                 encoding:NSUTF32LittleEndianStringEncoding] ?: @"";
}
static NSColor *color(COLORREF c) {
    return [NSColor colorWithSRGBRed:GetRValue(c) / 255. green:GetGValue(c) / 255.
                               blue:GetBValue(c) / 255. alpha:1];
}
static void clipTo(HDC dc, int x, int y, int r, int b) {
    CGContextClipToRect(dc, CGRectMake(x, y, r - x, b - y));
}
static void SaveDC(HDC dc) { CGContextSaveGState(dc); }
static void RestoreDC(HDC dc, int) { CGContextRestoreGState(dc); }
static bool IntersectRect(RECT *result, const RECT *a, const RECT *b) {
    *result = {std::max(a->left, b->left), std::max(a->top, b->top),
               std::min(a->right, b->right), std::min(a->bottom, b->bottom)};
    return result->left < result->right && result->top < result->bottom;
}
constexpr int ERROR = 0;
static int GetClipBox(HDC dc, RECT *out) {
    CGRect clip = CGContextGetClipBoundingBox(dc);
    if (CGRectIsEmpty(clip)) {
        *out = {};
        return ERROR;
    }
    double scale = backingScale();
    *out = {int(std::floor(CGRectGetMinX(clip) * scale)), int(std::floor(CGRectGetMinY(clip) * scale)),
            int(std::ceil(CGRectGetMaxX(clip) * scale)), int(std::ceil(CGRectGetMaxY(clip) * scale))};
    return 1;
}
static bool RectVisible(HDC dc, const RECT *r) {
    RECT clip{}, visible{};
    return GetClipBox(dc, &clip) && IntersectRect(&visible, r, &clip);
}
static void rect(HDC dc, RECT r, COLORREF fill, int radius = 0) {
    auto area = bounds(r);
    if (CGRectIsEmpty(area) || !CGRectIntersectsRect(CGContextGetClipBoundingBox(dc), area))
        return;
    [color(fill) setFill];
    if (radius <= 0) {
        CGContextFillRect(dc, area);
        return;
    }
    CGFloat corner = std::min({CGFloat(radius), area.size.width / 2, area.size.height / 2});
    auto path = CGPathCreateWithRoundedRect(area, corner, corner, nullptr);
    CGContextAddPath(dc, path);
    CGContextFillPath(dc);
    CGPathRelease(path);
}
static NSFont *font(int size, int weight = 400) {
    return [NSFont systemFontOfSize:size weight:weight >= 600 ? NSFontWeightSemibold
                                                            : NSFontWeightRegular];
}
static int textWidth(const wstring &s, int size) {
    return int(std::ceil([nativeString(s) sizeWithAttributes:@{NSFontAttributeName:font(size)}].width));
}
static void text(HDC dc, RECT r, const wstring &s, int size, COLORREF c = ink, int weight = 400,
                 UINT align = DT_LEFT) {
    NSRect area = bounds(r);
    if (s.empty() || NSIsEmptyRect(area) || !CGRectIntersectsRect(CGContextGetClipBoundingBox(dc), area))
        return;
    NSString *label = nativeString(s);
    if ([label containsString:@"Ctrl+"]) {
        label = [label stringByReplacingOccurrencesOfString:@"Ctrl+Shift+" withString:@"⇧⌘"];
        label = [label stringByReplacingOccurrencesOfString:@"Ctrl+Y" withString:@"⇧⌘Z"];
        label = [label stringByReplacingOccurrencesOfString:@"Ctrl+" withString:@"⌘"];
    }
    auto style = [NSMutableParagraphStyle new];
    style.alignment = (align & DT_CENTER) ? NSTextAlignmentCenter :
                      (align & DT_RIGHT) ? NSTextAlignmentRight : NSTextAlignmentLeft;
    bool wrap = align & DT_WORDBREAK;
    style.lineBreakMode = wrap ? NSLineBreakByWordWrapping : NSLineBreakByTruncatingTail;
    NSDictionary *attrs = @{NSFontAttributeName:font(size, weight),
                            NSForegroundColorAttributeName:color(c), NSParagraphStyleAttributeName:style};
    if (wrap) {
        [label drawWithRect:area options:NSStringDrawingUsesLineFragmentOrigin
                 attributes:attrs context:nil];
    } else {
        CGFloat h = [label sizeWithAttributes:attrs].height;
        area.origin.y += std::round((area.size.height - h) * backingScale() / 2) / backingScale();
        area.size.height = h;
        [label drawInRect:area withAttributes:attrs];
    }
}
static void stroke(HDC dc, int ax, int ay, int bx, int by, COLORREF c, int width = 1) {
    [color(c) setStroke];
    CGContextSetLineWidth(dc, width);
    CGContextMoveToPoint(dc, ax + .5, ay + .5);
    CGContextAddLineToPoint(dc, bx + .5, by + .5);
    CGContextStrokePath(dc);
}
static void wheelRing(HDC dc, int x, int y) {
    for (auto c : {black, knob}) {
        [color(c) setStroke];
        CGContextSetLineWidth(dc, c == black ? 3 : 1.6);
        CGContextStrokeEllipseInRect(dc, CGRectMake(x - 4, y - 4, 9, 9));
    }
}
static void levelHandle(HDC dc, double x, double y, int index) {
    [color(index == 0 ? black : index == 1 ? RGB(120, 126, 136) : knob) setFill];
    [color(muted) setStroke];
    CGContextSetLineWidth(dc, 1);
    CGPoint points[] = {{x, y + 10}, {x + 4, y + 14}, {x + 4, y + 19},
                        {x - 4, y + 19}, {x - 4, y + 14}};
    CGContextAddLines(dc, points, 5);
    CGContextClosePath(dc);
    CGContextDrawPath(dc, kCGPathFillStroke);
}
static void dimBackground(HDC dc, int w, int h) {
    CGContextSetRGBFillColor(dc, 0, 0, 0, 104. / 255);
    CGContextFillRect(dc, CGRectMake(0, 0, w, h));
}
static void blit(HDC dc, const cv::Mat &img, int x, int y, bool alpha) {
    // Retain the backing store until Quartz has consumed the pixels.
    auto data = CGDataProviderCreateWithData(new cv::Mat(img), img.data, img.rows * img.step[0],
        [](void *ctx, const void *, size_t) { delete static_cast<cv::Mat *>(ctx); });
    auto space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGBitmapInfo flags = CGBitmapInfo(kCGBitmapByteOrder32Little) |
                         (alpha ? kCGImageAlphaPremultipliedFirst : kCGImageAlphaNoneSkipFirst);
    auto image = CGImageCreate(img.cols, img.rows, 8, 32, img.step[0], space, flags, data, nullptr,
                               false, kCGRenderingIntentDefault);
    CGColorSpaceRelease(space);
    CGDataProviderRelease(data);
    if (!image)
        return;
    double scale = backingScale();
    CGContextSaveGState(dc);
    CGContextTranslateCTM(dc, x / scale, (y + img.rows) / scale);
    CGContextScaleCTM(dc, 1 / scale, -1 / scale);
    CGContextSetInterpolationQuality(dc, kCGInterpolationNone);
    CGContextDrawImage(dc, CGRectMake(0, 0, img.cols, img.rows), image);
    CGContextRestoreGState(dc);
    CGImageRelease(image);
}
