#include "desklog_sdk.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <curl/curl.h>
#include <libwebsockets.h>

// HTTP response writer callback for libcurl
struct http_response_data {
    char *data;
    size_t size;
};

static size_t write_response_callback(void *contents, size_t size, size_t nmemb, struct http_response_data *response) {
    size_t total_size = size * nmemb;
    char *new_data = realloc(response->data, response->size + total_size + 1);
    
    if (new_data == NULL) {
        printf("Failed to allocate memory for HTTP response\n");
        return 0;
    }
    
    response->data = new_data;
    memcpy(&(response->data[response->size]), contents, total_size);
    response->size += total_size;
    response->data[response->size] = 0;
    
    return total_size;
}

int desklog_send_udp_packet(const desklog_config_t *config, const void *data, size_t data_len) {
    int sockfd;
    struct sockaddr_in server_addr;
    
    sockfd = socket(AF_INET, SOCK_DGRAM, 0);
    if (sockfd < 0) {
        perror("UDP socket creation failed");
        return -1;
    }
    
    memset(&server_addr, 0, sizeof(server_addr));
    server_addr.sin_family = AF_INET;
    server_addr.sin_port = htons(config->udp_port);
    server_addr.sin_addr.s_addr = inet_addr(config->host);
    
    ssize_t sent = sendto(sockfd, data, data_len, 0, 
                         (const struct sockaddr*)&server_addr, sizeof(server_addr));
    
    close(sockfd);
    
    if (sent < 0) {
        perror("UDP sendto failed");
        return -1;
    }
    
    return 0;
}

// WebSocket callback function
static int websocket_callback(struct lws *wsi, enum lws_callback_reasons reason,
                             void *user, void *in, size_t len) {
    desklog_websocket_t *ws = (desklog_websocket_t*)lws_context_user(lws_get_context(wsi));
    
    switch (reason) {
        case LWS_CALLBACK_CLIENT_ESTABLISHED:
            printf("WebSocket connection established\n");
            ws->connected = 1;
            break;
            
        case LWS_CALLBACK_CLIENT_RECEIVE:
            printf("WebSocket received: %.*s\n", (int)len, (char*)in);
            break;
            
        case LWS_CALLBACK_CLIENT_CONNECTION_ERROR:
            printf("WebSocket connection error\n");
            ws->connected = 0;
            break;
            
        case LWS_CALLBACK_CLOSED:
            printf("WebSocket connection closed\n");
            ws->connected = 0;
            break;
            
        default:
            break;
    }
    
    return 0;
}

static struct lws_protocols protocols[] = {
    {
        "desklog-protocol",
        websocket_callback,
        0,
        1024,
    },
    { NULL, NULL, 0, 0 }
};

int desklog_setup_websocket(desklog_websocket_t *ws, const desklog_config_t *config) {
    struct lws_context_creation_info info;
    struct lws_client_connect_info ccinfo;
    
    memset(&info, 0, sizeof(info));
    info.port = CONTEXT_PORT_NO_LISTEN;
    info.protocols = protocols;
    info.user = ws;
    
    ws->context = lws_create_context(&info);
    if (!ws->context) {
        printf("Failed to create WebSocket context\n");
        return -1;
    }
    
    memset(&ccinfo, 0, sizeof(ccinfo));
    ccinfo.context = ws->context;
    ccinfo.address = config->host;
    ccinfo.port = config->http_port;
    ccinfo.path = "/ws";
    ccinfo.host = lws_canonical_hostname(ws->context);
    ccinfo.origin = "origin";
    ccinfo.protocol = protocols[0].name;
    
    ws->wsi = lws_client_connect_via_info(&ccinfo);
    if (!ws->wsi) {
        printf("Failed to connect WebSocket\n");
        lws_context_destroy(ws->context);
        return -1;
    }
    
    ws->connected = 0;
    ws->teardown_requested = 0;
    
    // Service the connection for a short time to establish
    for (int i = 0; i < 10 && !ws->connected; i++) {
        lws_service(ws->context, 100);
    }
    
    return ws->connected ? 0 : -1;
}

int desklog_teardown_websocket(desklog_websocket_t *ws) {
    if (!ws || !ws->context) {
        return -1;
    }
    
    ws->teardown_requested = 1;
    
    if (ws->wsi) {
        lws_close_reason(ws->wsi, LWS_CLOSE_STATUS_NORMAL, NULL, 0);
    }
    
    // Service for a short time to allow clean close
    for (int i = 0; i < 10; i++) {
        lws_service(ws->context, 50);
    }
    
    lws_context_destroy(ws->context);
    ws->context = NULL;
    ws->wsi = NULL;
    ws->connected = 0;
    
    return 0;
}

int desklog_send_websocket_message(desklog_websocket_t *ws, const char *message) {
    if (!ws || !ws->wsi || !ws->connected) {
        return -1;
    }
    
    size_t msg_len = strlen(message);
    unsigned char *buf = malloc(LWS_PRE + msg_len);
    if (!buf) {
        return -1;
    }
    
    memcpy(&buf[LWS_PRE], message, msg_len);
    
    int result = lws_write(ws->wsi, &buf[LWS_PRE], msg_len, LWS_WRITE_TEXT);
    
    free(buf);
    
    return (result < 0) ? -1 : 0;
}

desklog_http_response_t* desklog_send_http_message(const desklog_config_t *config, 
                                                   const char *method, 
                                                   const char *endpoint, 
                                                   const char *data) {
    CURL *curl;
    CURLcode res;
    desklog_http_response_t *response = NULL;
    struct http_response_data http_data = {0};
    char url[512];
    
    curl = curl_easy_init();
    if (!curl) {
        return NULL;
    }
    
    response = malloc(sizeof(desklog_http_response_t));
    if (!response) {
        curl_easy_cleanup(curl);
        return NULL;
    }
    
    snprintf(url, sizeof(url), "http://%s:%d%s", config->host, config->http_port, endpoint);
    
    curl_easy_setopt(curl, CURLOPT_URL, url);
    curl_easy_setopt(curl, CURLOPT_WRITEFUNCTION, write_response_callback);
    curl_easy_setopt(curl, CURLOPT_WRITEDATA, &http_data);
    curl_easy_setopt(curl, CURLOPT_TIMEOUT, 30L);
    
    if (strcmp(method, "POST") == 0) {
        curl_easy_setopt(curl, CURLOPT_POST, 1L);
        if (data) {
            curl_easy_setopt(curl, CURLOPT_POSTFIELDS, data);
            curl_easy_setopt(curl, CURLOPT_POSTFIELDSIZE, strlen(data));
            
            struct curl_slist *headers = NULL;
            headers = curl_slist_append(headers, "Content-Type: application/json");
            curl_easy_setopt(curl, CURLOPT_HTTPHEADER, headers);
        }
    } else if (strcmp(method, "PUT") == 0) {
        curl_easy_setopt(curl, CURLOPT_CUSTOMREQUEST, "PUT");
        if (data) {
            curl_easy_setopt(curl, CURLOPT_POSTFIELDS, data);
        }
    } else if (strcmp(method, "DELETE") == 0) {
        curl_easy_setopt(curl, CURLOPT_CUSTOMREQUEST, "DELETE");
    }
    
    res = curl_easy_perform(curl);
    
    if (res == CURLE_OK) {
        long status_code;
        curl_easy_getinfo(curl, CURLINFO_RESPONSE_CODE, &status_code);
        response->status_code = (int)status_code;
        response->body = http_data.data;
        response->body_size = http_data.size;
    } else {
        response->status_code = -1;
        response->body = NULL;
        response->body_size = 0;
        if (http_data.data) {
            free(http_data.data);
        }
    }
    
    curl_easy_cleanup(curl);
    
    return response;
}

desklog_http_response_t* desklog_receive_http_message(const desklog_config_t *config, 
                                                      const char *endpoint) {
    return desklog_send_http_message(config, "GET", endpoint, NULL);
}

void desklog_free_http_response(desklog_http_response_t *response) {
    if (response) {
        if (response->body) {
            free(response->body);
        }
        free(response);
    }
}