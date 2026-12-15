/*
 * Slugline — Native macOS WKWebView Desktop Host
 * Zero-dependency Cocoa + WebKit wrapper that runs the bundled Slugline
 * Python engine on an ephemeral localhost port and presents it in a native
 * macOS window with native Save/Download dialogs and clean Cmd+Q shutdown.
 */

#import <Cocoa/Cocoa.h>
#import <WebKit/WebKit.h>
#import <arpa/inet.h>
#import <netinet/in.h>
#import <sys/socket.h>
#import <unistd.h>

static int find_free_port(void) {
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) return 8765;
    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_len = sizeof(addr);
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    addr.sin_port = 0;
    int port = 8765;
    if (bind(fd, (struct sockaddr *)&addr, sizeof(addr)) == 0) {
        socklen_t len = sizeof(addr);
        if (getsockname(fd, (struct sockaddr *)&addr, &len) == 0) {
            port = ntohs(addr.sin_port);
        }
    }
    close(fd);
    return port;
}

static BOOL wait_for_server(int port, NSTask *task, double timeoutSeconds) {
    NSURL *healthURL = [NSURL URLWithString:[NSString stringWithFormat:@"http://127.0.0.1:%d/api/state", port]];
    NSURLSessionConfiguration *cfg = [NSURLSessionConfiguration ephemeralSessionConfiguration];
    cfg.timeoutIntervalForRequest = 0.5;
    NSURLSession *session = [NSURLSession sessionWithConfiguration:cfg];

    NSDate *deadline = [NSDate dateWithTimeIntervalSinceNow:timeoutSeconds];
    while ([deadline timeIntervalSinceNow] > 0) {
        if (task && !task.isRunning) {
            return NO;
        }
        dispatch_semaphore_t sem = dispatch_semaphore_create(0);
        __block BOOL ok = NO;
        NSURLSessionDataTask *dt = [session dataTaskWithURL:healthURL completionHandler:^(NSData *data, NSURLResponse *resp, NSError *err) {
            if (!err && [resp isKindOfClass:[NSHTTPURLResponse class]]) {
                NSHTTPURLResponse *hr = (NSHTTPURLResponse *)resp;
                if (hr.statusCode == 200) {
                    ok = YES;
                }
            }
            dispatch_semaphore_signal(sem);
        }];
        [dt resume];
        dispatch_semaphore_wait(sem, dispatch_time(DISPATCH_TIME_NOW, (int64_t)(0.6 * NSEC_PER_SEC)));
        if (ok) {
            [session invalidateAndCancel];
            return YES;
        }
        usleep(100000); // 100ms
    }
    [session invalidateAndCancel];
    return NO;
}

static NSString *resolve_python(void) {
    NSArray<NSString *> *candidates = @[
        @"/opt/homebrew/bin/python3",
        @"/usr/local/bin/python3",
        @"/Library/Frameworks/Python.framework/Versions/Current/bin/python3",
        @"/usr/bin/python3",
    ];
    NSFileManager *fm = [NSFileManager defaultManager];
    for (NSString *path in candidates) {
        if ([fm isExecutableFileAtPath:path]) {
            return path;
        }
    }
    return @"/usr/bin/python3";
}

@interface SluglineAppDelegate : NSObject <NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate>
@property (strong) NSWindow *window;
@property (strong) WKWebView *webView;
@property (strong) NSTask *serverTask;
@property (assign) int port;
@property (copy) NSString *initialFile;
@property (assign) BOOL serverStarted;
@property (strong) NSMapTable<WKDownload *, NSArray<NSURL *> *> *pendingExports;
@end

@implementation SluglineAppDelegate

- (BOOL)application:(NSApplication *)sender openFile:(NSString *)filename {
    if (!self.serverStarted) {
        self.initialFile = filename;
        return YES;
    }
    // If already running, import the opened file via /api/import
    NSData *data = [NSData dataWithContentsOfFile:filename];
    if (!data) return NO;
    NSString *b64 = [data base64EncodedStringWithOptions:0];
    NSDictionary *payload = @{ @"filename": [filename lastPathComponent], @"contentBase64": b64 };
    NSData *json = [NSJSONSerialization dataWithJSONObject:payload options:0 error:nil];
    NSURL *url = [NSURL URLWithString:[NSString stringWithFormat:@"http://127.0.0.1:%d/api/import", self.port]];
    NSMutableURLRequest *req = [NSMutableURLRequest requestWithURL:url];
    req.HTTPMethod = @"POST";
    [req setValue:@"application/json" forHTTPHeaderField:@"Content-Type"];
    req.HTTPBody = json;
    [[[NSURLSession sharedSession] dataTaskWithRequest:req completionHandler:^(NSData *d, NSURLResponse *r, NSError *e) {
        dispatch_async(dispatch_get_main_queue(), ^{
            [self.webView reload];
            [self.window makeKeyAndOrderFront:nil];
        });
    }] resume];
    return YES;
}

- (void)setupMenus {
    NSMenu *menubar = [[NSMenu alloc] init];
    [NSApp setMainMenu:menubar];

    // App menu
    NSMenuItem *appMenuItem = [[NSMenuItem alloc] init];
    [menubar addItem:appMenuItem];
    NSMenu *appMenu = [[NSMenu alloc] initWithTitle:@"Slugline"];
    [appMenu addItemWithTitle:@"About Slugline" action:@selector(orderFrontStandardAboutPanel:) keyEquivalent:@""];
    [appMenu addItem:[NSMenuItem separatorItem]];
    [appMenu addItemWithTitle:@"Hide Slugline" action:@selector(hide:) keyEquivalent:@"h"];
    [appMenu addItem:[NSMenuItem separatorItem]];
    [appMenu addItemWithTitle:@"Quit Slugline" action:@selector(terminate:) keyEquivalent:@"q"];
    [appMenuItem setSubmenu:appMenu];

    // Edit menu (enables native Cmd+C / Cmd+V / Cmd+X / Cmd+A / Cmd+Z in WKWebView)
    NSMenuItem *editMenuItem = [[NSMenuItem alloc] init];
    [menubar addItem:editMenuItem];
    NSMenu *editMenu = [[NSMenu alloc] initWithTitle:@"Edit"];
    [editMenu addItemWithTitle:@"Undo" action:@selector(undo:) keyEquivalent:@"z"];
    [editMenu addItemWithTitle:@"Redo" action:@selector(redo:) keyEquivalent:@"Z"];
    [editMenu addItem:[NSMenuItem separatorItem]];
    [editMenu addItemWithTitle:@"Cut" action:@selector(cut:) keyEquivalent:@"x"];
    [editMenu addItemWithTitle:@"Copy" action:@selector(copy:) keyEquivalent:@"c"];
    [editMenu addItemWithTitle:@"Paste" action:@selector(paste:) keyEquivalent:@"v"];
    [editMenu addItemWithTitle:@"Select All" action:@selector(selectAll:) keyEquivalent:@"a"];
    [editMenuItem setSubmenu:editMenu];

    // Window menu
    NSMenuItem *winMenuItem = [[NSMenuItem alloc] init];
    [menubar addItem:winMenuItem];
    NSMenu *winMenu = [[NSMenu alloc] initWithTitle:@"Window"];
    [winMenu addItemWithTitle:@"Minimize" action:@selector(performMiniaturize:) keyEquivalent:@"m"];
    [winMenu addItemWithTitle:@"Zoom" action:@selector(performZoom:) keyEquivalent:@""];
    [winMenu addItemWithTitle:@"Close" action:@selector(performClose:) keyEquivalent:@"w"];
    [winMenuItem setSubmenu:winMenu];
}

- (void)startBackend {
    self.port = find_free_port();
    NSString *resourcesPath = [[NSBundle mainBundle] resourcePath];
    NSString *appCodePath = [resourcesPath stringByAppendingPathComponent:@"app"];
    NSString *pythonPath = resolve_python();

    NSTask *task = [[NSTask alloc] init];
    task.executableURL = [NSURL fileURLWithPath:pythonPath];

    NSMutableArray<NSString *> *args = [NSMutableArray arrayWithObjects:
        @"-m", @"mm_next.cli", @"web",
        @"--host", @"127.0.0.1",
        @"--port", [NSString stringWithFormat:@"%d", self.port],
        @"--no-browser",
        nil];
    if (self.initialFile && [[NSFileManager defaultManager] fileExistsAtPath:self.initialFile]) {
        [args addObject:self.initialFile];
    }
    task.arguments = args;

    NSMutableDictionary<NSString *, NSString *> *env = [NSMutableDictionary dictionaryWithDictionary:[[NSProcessInfo processInfo] environment]];
    env[@"PYTHONPATH"] = appCodePath;
    env[@"PYTHONUNBUFFERED"] = @"1";
    task.environment = env;

    // Log stderr/stdout to ~/Library/Logs/Slugline.log
    NSString *logDir = [NSHomeDirectory() stringByAppendingPathComponent:@"Library/Logs"];
    [[NSFileManager defaultManager] createDirectoryAtPath:logDir withIntermediateDirectories:YES attributes:nil error:nil];
    NSString *logPath = [logDir stringByAppendingPathComponent:@"Slugline.log"];
    [[NSFileManager defaultManager] createFileAtPath:logPath contents:nil attributes:nil];
    NSFileHandle *logHandle = [NSFileHandle fileHandleForWritingAtPath:logPath];
    [logHandle seekToEndOfFile];
    task.standardOutput = logHandle;
    task.standardError = logHandle;

    NSError *err = nil;
    if (![task launchAndReturnError:&err]) {
        NSAlert *alert = [[NSAlert alloc] init];
        alert.messageText = @"Slugline failed to start engine";
        alert.informativeText = err ? err.localizedDescription : @"Could not launch Python 3.";
        [alert runModal];
        [NSApp terminate:nil];
        return;
    }
    self.serverTask = task;
    self.serverStarted = YES;
}

- (void)applicationDidFinishLaunching:(NSNotification *)notification {
    [self setupMenus];
    [self startBackend];

    if (!wait_for_server(self.port, self.serverTask, 12.0)) {
        NSAlert *alert = [[NSAlert alloc] init];
        alert.messageText = @"Slugline engine did not respond";
        alert.informativeText = @"Check ~/Library/Logs/Slugline.log for details.";
        [alert runModal];
        [NSApp terminate:nil];
        return;
    }

    NSRect frame = NSMakeRect(0, 0, 1280, 860);
    NSWindowStyleMask style = NSWindowStyleMaskTitled | NSWindowStyleMaskClosable |
                              NSWindowStyleMaskMiniaturizable | NSWindowStyleMaskResizable;
    self.window = [[NSWindow alloc] initWithContentRect:frame styleMask:style backing:NSBackingStoreBuffered defer:NO];
    self.window.title = @"Slugline";
    self.window.minSize = NSMakeSize(820, 600);
    self.window.delegate = self;
    self.window.appearance = [NSAppearance appearanceNamed:NSAppearanceNameDarkAqua];
    [self.window center];

    WKWebViewConfiguration *cfg = [[WKWebViewConfiguration alloc] init];
    [cfg.preferences setValue:@YES forKey:@"developerExtrasEnabled"];
    self.webView = [[WKWebView alloc] initWithFrame:self.window.contentView.bounds configuration:cfg];
    self.webView.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
    self.webView.navigationDelegate = self;
    self.webView.UIDelegate = self;

    [self.window.contentView addSubview:self.webView];
    [self.window makeKeyAndOrderFront:nil];
    [NSApp activateIgnoringOtherApps:YES];

    NSURL *url = [NSURL URLWithString:[NSString stringWithFormat:@"http://127.0.0.1:%d/", self.port]];
    [self.webView loadRequest:[NSURLRequest requestWithURL:url]];
}

// Handle file exports (PDF, FDX, SCR, Fountain, MMX, CSV) via native macOS Save Panel
- (void)webView:(WKWebView *)webView
decidePolicyForNavigationResponse:(WKNavigationResponse *)navigationResponse
decisionHandler:(void (^)(WKNavigationResponsePolicy))decisionHandler {
    if ([navigationResponse.response isKindOfClass:[NSHTTPURLResponse class]]) {
        NSHTTPURLResponse *httpResp = (NSHTTPURLResponse *)navigationResponse.response;
        NSString *disp = httpResp.allHeaderFields[@"Content-Disposition"];
        if (disp && [disp.lowercaseString containsString:@"attachment"]) {
            decisionHandler(WKNavigationResponsePolicyDownload);
            return;
        }
    }
    decisionHandler(WKNavigationResponsePolicyAllow);
}

- (void)webView:(WKWebView *)webView
navigationResponse:(WKNavigationResponse *)navigationResponse
didBecomeDownload:(WKDownload *)download {
    if (!self.pendingExports) self.pendingExports = [NSMapTable weakToStrongObjectsMapTable];
    download.delegate = self;
}

- (void)download:(WKDownload *)download
decideDestinationUsingResponse:(NSURLResponse *)response
suggestedFilename:(NSString *)suggestedFilename
completionHandler:(void (^)(NSURL * _Nullable destination))completionHandler {
    dispatch_async(dispatch_get_main_queue(), ^{
        NSSavePanel *panel = [NSSavePanel savePanel];
        panel.nameFieldStringValue = suggestedFilename ?: @"slugline_export";
        [panel beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse result) {
            if (result == NSModalResponseOK && panel.URL) {
                // Stage on the destination volume. Keep the approved original until all bytes arrive.
                NSURL *directory = [panel.URL URLByDeletingLastPathComponent];
                NSString *name = [NSString stringWithFormat:@".slugline-%@.part", NSUUID.UUID.UUIDString];
                NSURL *stage = [directory URLByAppendingPathComponent:name];
                [self.pendingExports setObject:@[stage, panel.URL] forKey:download];
                completionHandler(stage);
            } else {
                completionHandler(nil);
            }
        }];
    });
}

- (void)downloadDidFinish:(WKDownload *)download {
    NSArray<NSURL *> *paths = [self.pendingExports objectForKey:download];
    if (!paths) return;
    [self.pendingExports removeObjectForKey:download];
    NSFileManager *fm = NSFileManager.defaultManager;
    NSError *error = nil;
    if ([fm fileExistsAtPath:paths[1].path]) {
        [fm replaceItemAtURL:paths[1] withItemAtURL:paths[0] backupItemName:nil
                    options:0 resultingItemURL:nil error:&error];
    } else {
        [fm moveItemAtURL:paths[0] toURL:paths[1] error:&error];
    }
    if (error) [NSApp presentError:error];
}

- (void)download:(WKDownload *)download didFailWithError:(NSError *)error resumeData:(NSData *)resumeData {
    NSArray<NSURL *> *paths = [self.pendingExports objectForKey:download];
    if (paths) {
        [self.pendingExports removeObjectForKey:download];
        [NSFileManager.defaultManager removeItemAtURL:paths[0] error:nil];
        [NSApp presentError:error];
    }
}

// Handle <input type="file"> dialogs natively
- (void)webView:(WKWebView *)webView
runOpenPanelWithParameters:(WKOpenPanelParameters *)parameters
initiatedByFrame:(WKFrameInfo *)frame
completionHandler:(void (^)(NSArray<NSURL *> * _Nullable URLs))completionHandler {
    NSOpenPanel *panel = [NSOpenPanel openPanel];
    panel.allowsMultipleSelection = parameters.allowsMultipleSelection;
    panel.canChooseDirectories = NO;
    panel.canChooseFiles = YES;
    [panel beginSheetModalForWindow:self.window completionHandler:^(NSModalResponse result) {
        if (result == NSModalResponseOK) {
            completionHandler(panel.URLs);
        } else {
            completionHandler(nil);
        }
    }];
}

- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)sender {
    return YES;
}

- (void)applicationWillTerminate:(NSNotification *)notification {
    if (self.serverTask && self.serverTask.isRunning) {
        [self.serverTask terminate];
        [self.serverTask waitUntilExit];
    }
}

@end

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        NSApplication *app = [NSApplication sharedApplication];
        [app setActivationPolicy:NSApplicationActivationPolicyRegular];
        SluglineAppDelegate *delegate = [[SluglineAppDelegate alloc] init];
        // Optional CLI file argument when launched directly
        if (argc > 1 && argv[1][0] != '-') {
            delegate.initialFile = [NSString stringWithUTF8String:argv[1]];
        }
        [app setDelegate:delegate];
        [app run];
    }
    return 0;
}
