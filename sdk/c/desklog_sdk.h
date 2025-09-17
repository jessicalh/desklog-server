#ifndef DESKLOG_SDK_H
#define DESKLOG_SDK_H

#include <sys/types.h>
#include <libwebsockets.h>

#ifdef __cplusplus
extern "C" {
#endif

// SDK configuration structure
typedef struct {
    char host[256];
    int http_port;
    int udp_port;
} desklog_config_t;

// WebSocket connection structure
typedef struct {
    struct lws_context *context;
    struct lws *wsi;
    int connected;
    int teardown_requested;
} desklog_websocket_t;

// HTTP response structure
typedef struct {
    int status_code;
    char *body;
    size_t body_size;
} desklog_http_response_t;

// Function declarations
int desklog_send_udp_packet(const desklog_config_t *config, const void *data, size_t data_len);
int desklog_setup_websocket(desklog_websocket_t *ws, const desklog_config_t *config);
int desklog_teardown_websocket(desklog_websocket_t *ws);
int desklog_send_websocket_message(desklog_websocket_t *ws, const char *message);
desklog_http_response_t* desklog_send_http_message(const desklog_config_t *config, 
                                                   const char *method, 
                                                   const char *endpoint, 
                                                   const char *data);
desklog_http_response_t* desklog_receive_http_message(const desklog_config_t *config, 
                                                      const char *endpoint);
void desklog_free_http_response(desklog_http_response_t *response);

#ifdef __cplusplus
}
#endif

#endif // DESKLOG_SDK_H