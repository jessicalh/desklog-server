#import "DesklogSDK.h"
#import <Network/Network.h>

@interface DesklogSDK () <NSURLSessionWebSocketDelegate>

@property (nonatomic, strong) NSString *host;
@property (nonatomic, assign) NSInteger httpPort;
@property (nonatomic, assign) NSInteger udpPort;
@property (nonatomic, strong) NSURLSession *urlSession;
@property (nonatomic, strong, nullable) NSURLSessionWebSocketTask *webSocketTask;
@property (nonatomic, strong) NSOperationQueue *operationQueue;

@end

@implementation DesklogSDK

- (instancetype)initWithHost:(NSString *)host httpPort:(NSInteger)httpPort udpPort:(NSInteger)udpPort {
    self = [super init];
    if (self) {
        _host = host;
        _httpPort = httpPort;
        _udpPort = udpPort;
        
        NSURLSessionConfiguration *config = [NSURLSessionConfiguration defaultSessionConfiguration];
        config.timeoutIntervalForRequest = 30.0;
        config.timeoutIntervalForResource = 30.0;
        
        _operationQueue = [[NSOperationQueue alloc] init];
        _urlSession = [NSURLSession sessionWithConfiguration:config delegate:self delegateQueue:_operationQueue];
    }
    return self;
}

- (instancetype)init {
    return [self initWithHost:@"127.0.0.1" httpPort:3000 udpPort:3001];
}

- (void)dealloc {
    [self teardownWebSocket];
    [self.urlSession invalidateAndCancel];
}

#pragma mark - UDP Operations

- (BOOL)sendUdpPacket:(NSData *)data {
    __block BOOL success = NO;
    __block BOOL completed = NO;
    
    [self sendUdpPacketAsync:data completion:^(BOOL result, NSError *error) {
        success = result;
        completed = YES;
    }];
    
    // Wait for completion (not ideal but matches synchronous interface)
    while (!completed) {
        [[NSRunLoop currentRunLoop] runMode:NSDefaultRunLoopMode beforeDate:[NSDate dateWithTimeIntervalSinceNow:0.01]];
    }
    
    return success;
}

- (void)sendUdpPacketAsync:(NSData *)data completion:(void (^)(BOOL success, NSError * _Nullable error))completion {
    dispatch_async(dispatch_get_global_queue(DISPATCH_QUEUE_PRIORITY_DEFAULT, 0), ^{
        nw_endpoint_t endpoint = nw_endpoint_create_host(self.host.UTF8String, [NSString stringWithFormat:@"%ld", (long)self.udpPort].UTF8String);
        nw_parameters_t parameters = nw_parameters_create_secure_udp(NW_PARAMETERS_DISABLE_PROTOCOL, NW_PARAMETERS_DEFAULT_CONFIGURATION);
        
        nw_connection_t connection = nw_connection_create(endpoint, parameters);
        
        nw_connection_set_state_changed_handler(connection, ^(nw_connection_state_t state, nw_error_t error) {
            switch (state) {
                case nw_connection_state_ready: {
                    nw_connection_send(connection, dispatch_data_create(data.bytes, data.length, nil, DISPATCH_DATA_DESTRUCTOR_DEFAULT), NW_CONNECTION_DEFAULT_MESSAGE_CONTEXT, true, ^(nw_error_t send_error) {
                        nw_connection_cancel(connection);
                        
                        dispatch_async(dispatch_get_main_queue(), ^{
                            if (send_error) {
                                NSError *nsError = [NSError errorWithDomain:@"DesklogSDKErrorDomain" code:1001 userInfo:@{NSLocalizedDescriptionKey: @"UDP send failed"}];
                                completion(NO, nsError);
                            } else {
                                completion(YES, nil);
                            }
                        });
                    });
                    break;
                }
                case nw_connection_state_failed: {
                    nw_connection_cancel(connection);
                    dispatch_async(dispatch_get_main_queue(), ^{
                        NSError *nsError = [NSError errorWithDomain:@"DesklogSDKErrorDomain" code:1002 userInfo:@{NSLocalizedDescriptionKey: @"UDP connection failed"}];
                        completion(NO, nsError);
                    });
                    break;
                }
                default:
                    break;
            }
        });
        
        nw_connection_start(connection);
    });
}

#pragma mark - WebSocket Operations

- (BOOL)setupWebSocket {
    __block BOOL success = NO;
    __block BOOL completed = NO;
    
    [self setupWebSocketWithCompletion:^(BOOL result, NSError *error) {
        success = result;
        completed = YES;
    }];
    
    // Wait for completion (not ideal but matches synchronous interface)
    while (!completed) {
        [[NSRunLoop currentRunLoop] runMode:NSDefaultRunLoopMode beforeDate:[NSDate dateWithTimeIntervalSinceNow:0.01]];
    }
    
    return success;
}

- (void)setupWebSocketWithCompletion:(void (^)(BOOL success, NSError * _Nullable error))completion {
    if (self.webSocketTask) {
        [self teardownWebSocket];
    }
    
    NSString *urlString = [NSString stringWithFormat:@"ws://%@:%ld/ws", self.host, (long)self.httpPort];
    NSURLRequest *request = [NSURLRequest requestWithURL:[NSURL URLWithString:urlString]];
    
    self.webSocketTask = [self.urlSession webSocketTaskWithRequest:request];
    
    [self.webSocketTask resumeWithCompletionHandler:^(NSError * _Nullable error) {
        if (error) {
            completion(NO, error);
        } else {
            [self startWebSocketReceive];
            completion(YES, nil);
            
            if ([self.webSocketDelegate respondsToSelector:@selector(webSocketDidConnect)]) {
                dispatch_async(dispatch_get_main_queue(), ^{
                    [self.webSocketDelegate webSocketDidConnect];
                });
            }
        }
    }];
}

- (BOOL)teardownWebSocket {
    __block BOOL completed = NO;
    
    [self teardownWebSocketWithCompletion:^(BOOL success) {
        completed = YES;
    }];
    
    // Wait for completion
    while (!completed) {
        [[NSRunLoop currentRunLoop] runMode:NSDefaultRunLoopMode beforeDate:[NSDate dateWithTimeIntervalSinceNow:0.01]];
    }
    
    return YES;
}

- (void)teardownWebSocketWithCompletion:(void (^)(BOOL success))completion {
    if (self.webSocketTask) {
        [self.webSocketTask cancelWithCloseCode:NSURLSessionWebSocketCloseCodeNormalClosure reason:nil];
        self.webSocketTask = nil;
    }
    completion(YES);
}

- (BOOL)sendWebSocketMessage:(NSString *)message {
    __block BOOL success = NO;
    __block BOOL completed = NO;
    
    [self sendWebSocketMessageAsync:message completion:^(BOOL result, NSError *error) {
        success = result;
        completed = YES;
    }];
    
    // Wait for completion
    while (!completed) {
        [[NSRunLoop currentRunLoop] runMode:NSDefaultRunLoopMode beforeDate:[NSDate dateWithTimeIntervalSinceNow:0.01]];
    }
    
    return success;
}

- (void)sendWebSocketMessageAsync:(NSString *)message completion:(void (^)(BOOL success, NSError * _Nullable error))completion {
    if (!self.webSocketTask) {
        NSError *error = [NSError errorWithDomain:@"DesklogSDKErrorDomain" code:2001 userInfo:@{NSLocalizedDescriptionKey: @"WebSocket not connected"}];
        completion(NO, error);
        return;
    }
    
    NSURLSessionWebSocketMessage *webSocketMessage = [[NSURLSessionWebSocketMessage alloc] initWithString:message];
    
    [self.webSocketTask sendMessage:webSocketMessage completionHandler:^(NSError * _Nullable error) {
        completion(error == nil, error);
    }];
}

- (void)startWebSocketReceive {
    if (!self.webSocketTask) {
        return;
    }
    
    [self.webSocketTask receiveMessageWithCompletionHandler:^(NSURLSessionWebSocketMessage * _Nullable message, NSError * _Nullable error) {
        if (error) {
            if ([self.webSocketDelegate respondsToSelector:@selector(webSocketDidDisconnect:)]) {
                dispatch_async(dispatch_get_main_queue(), ^{
                    [self.webSocketDelegate webSocketDidDisconnect:error];
                });
            }
            return;
        }
        
        if (message.type == NSURLSessionWebSocketMessageTypeString) {
            if ([self.webSocketDelegate respondsToSelector:@selector(webSocketDidReceiveMessage:)]) {
                dispatch_async(dispatch_get_main_queue(), ^{
                    [self.webSocketDelegate webSocketDidReceiveMessage:message.string];
                });
            }
        }
        
        // Continue receiving
        [self startWebSocketReceive];
    }];
}

#pragma mark - HTTP Operations

- (nullable NSURLSessionDataTask *)sendHttpMessageWithEndpoint:(NSString *)endpoint
                                                        method:(NSString *)method
                                                          data:(nullable NSDictionary *)data
                                                    completion:(void (^)(NSData * _Nullable data, NSURLResponse * _Nullable response, NSError * _Nullable error))completion {
    
    NSString *urlString = [NSString stringWithFormat:@"http://%@:%ld%@", self.host, (long)self.httpPort, endpoint];
    NSMutableURLRequest *request = [NSMutableURLRequest requestWithURL:[NSURL URLWithString:urlString]];
    request.HTTPMethod = method.uppercaseString;
    
    if (data && ([method.uppercaseString isEqualToString:@"POST"] || [method.uppercaseString isEqualToString:@"PUT"])) {
        NSError *jsonError;
        NSData *jsonData = [NSJSONSerialization dataWithJSONObject:data options:0 error:&jsonError];
        
        if (jsonError) {
            completion(nil, nil, jsonError);
            return nil;
        }
        
        request.HTTPBody = jsonData;
        [request setValue:@"application/json" forHTTPHeaderField:@"Content-Type"];
    }
    
    NSURLSessionDataTask *task = [self.urlSession dataTaskWithRequest:request completionHandler:completion];
    [task resume];
    
    return task;
}

- (nullable NSURLSessionDataTask *)receiveHttpMessageWithEndpoint:(NSString *)endpoint
                                                       completion:(void (^)(NSDictionary * _Nullable responseData, NSError * _Nullable error))completion {
    
    return [self sendHttpMessageWithEndpoint:endpoint
                                      method:@"GET"
                                        data:nil
                                  completion:^(NSData * _Nullable data, NSURLResponse * _Nullable response, NSError * _Nullable error) {
        
        if (error) {
            completion(nil, error);
            return;
        }
        
        if (!data) {
            NSError *noDataError = [NSError errorWithDomain:@"DesklogSDKErrorDomain" code:3001 userInfo:@{NSLocalizedDescriptionKey: @"No data received"}];
            completion(nil, noDataError);
            return;
        }
        
        NSError *jsonError;
        id jsonObject = [NSJSONSerialization JSONObjectWithData:data options:0 error:&jsonError];
        
        if (jsonError) {
            completion(nil, jsonError);
            return;
        }
        
        if ([jsonObject isKindOfClass:[NSDictionary class]]) {
            completion((NSDictionary *)jsonObject, nil);
        } else {
            NSError *typeError = [NSError errorWithDomain:@"DesklogSDKErrorDomain" code:3002 userInfo:@{NSLocalizedDescriptionKey: @"Response is not a JSON object"}];
            completion(nil, typeError);
        }
    }];
}

#pragma mark - NSURLSessionWebSocketDelegate

- (void)URLSession:(NSURLSession *)session webSocketTask:(NSURLSessionWebSocketTask *)webSocketTask didOpenWithProtocol:(NSString *)protocol {
    // WebSocket connection opened - handled in setup completion
}

- (void)URLSession:(NSURLSession *)session webSocketTask:(NSURLSessionWebSocketTask *)webSocketTask didCloseWithCode:(NSURLSessionWebSocketCloseCode)closeCode reason:(NSData *)reason {
    if ([self.webSocketDelegate respondsToSelector:@selector(webSocketDidDisconnect:)]) {
        dispatch_async(dispatch_get_main_queue(), ^{
            [self.webSocketDelegate webSocketDidDisconnect:nil];
        });
    }
}

@end