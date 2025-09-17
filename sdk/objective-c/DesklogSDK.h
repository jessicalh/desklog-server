#import <Foundation/Foundation.h>

NS_ASSUME_NONNULL_BEGIN

@protocol DesklogWebSocketDelegate <NSObject>
@optional
- (void)webSocketDidReceiveMessage:(NSString *)message;
- (void)webSocketDidConnect;
- (void)webSocketDidDisconnect:(NSError * _Nullable)error;
@end

@interface DesklogSDK : NSObject

@property (nonatomic, weak, nullable) id<DesklogWebSocketDelegate> webSocketDelegate;

- (instancetype)initWithHost:(NSString *)host httpPort:(NSInteger)httpPort udpPort:(NSInteger)udpPort;
- (instancetype)init; // Uses default host: 127.0.0.1, httpPort: 3000, udpPort: 3001

// UDP operations
- (BOOL)sendUdpPacket:(NSData *)data;
- (void)sendUdpPacketAsync:(NSData *)data completion:(void (^)(BOOL success, NSError * _Nullable error))completion;

// WebSocket operations
- (BOOL)setupWebSocket;
- (void)setupWebSocketWithCompletion:(void (^)(BOOL success, NSError * _Nullable error))completion;
- (BOOL)teardownWebSocket;
- (void)teardownWebSocketWithCompletion:(void (^)(BOOL success))completion;
- (BOOL)sendWebSocketMessage:(NSString *)message;
- (void)sendWebSocketMessageAsync:(NSString *)message completion:(void (^)(BOOL success, NSError * _Nullable error))completion;

// HTTP operations
- (nullable NSURLSessionDataTask *)sendHttpMessageWithEndpoint:(NSString *)endpoint
                                                        method:(NSString *)method
                                                          data:(nullable NSDictionary *)data
                                                    completion:(void (^)(NSData * _Nullable data, NSURLResponse * _Nullable response, NSError * _Nullable error))completion;

- (nullable NSURLSessionDataTask *)receiveHttpMessageWithEndpoint:(NSString *)endpoint
                                                       completion:(void (^)(NSDictionary * _Nullable responseData, NSError * _Nullable error))completion;

@end

NS_ASSUME_NONNULL_END