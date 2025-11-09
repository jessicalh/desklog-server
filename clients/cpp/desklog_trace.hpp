/**
 * Desklog Trace Client - C++ Header-Only Library
 *
 * Simple, dependency-minimal trace event client for HLS debugging.
 * Sends trace events to Desklog server via HTTP, WebSocket, or UDP.
 *
 * Usage:
 *   DesklogTrace tracer("http://localhost:3000");
 *   tracer.trace("my_trace_id", "client", "hls_player", "segment_request", {{"url", "/segment.m3u8"}});
 */

#ifndef DESKLOG_TRACE_HPP
#define DESKLOG_TRACE_HPP

#include <string>
#include <map>
#include <memory>
#include <chrono>
#include <sstream>
#include <iomanip>
#include <random>
#include <mutex>

#ifdef _WIN32
    #include <winsock2.h>
    #include <ws2tcpip.h>
    #pragma comment(lib, "ws2_32.lib")
#else
    #include <sys/socket.h>
    #include <netinet/in.h>
    #include <arpa/inet.h>
    #include <unistd.h>
    #include <netdb.h>
#endif

namespace desklog {

// Simple JSON builder (minimal, no external dependencies)
class JsonBuilder {
public:
    JsonBuilder& add(const std::string& key, const std::string& value) {
        items_.push_back("\"" + escape(key) + "\":\"" + escape(value) + "\"");
        return *this;
    }

    JsonBuilder& add(const std::string& key, int64_t value) {
        items_.push_back("\"" + escape(key) + "\":" + std::to_string(value));
        return *this;
    }

    JsonBuilder& add_object(const std::string& key, const std::string& json_obj) {
        items_.push_back("\"" + escape(key) + "\":" + json_obj);
        return *this;
    }

    JsonBuilder& add_map(const std::string& key, const std::map<std::string, std::string>& map) {
        std::string obj = "{";
        bool first = true;
        for (const auto& kv : map) {
            if (!first) obj += ",";
            obj += "\"" + escape(kv.first) + "\":\"" + escape(kv.second) + "\"";
            first = false;
        }
        obj += "}";
        return add_object(key, obj);
    }

    std::string build() const {
        std::string json = "{";
        for (size_t i = 0; i < items_.size(); ++i) {
            if (i > 0) json += ",";
            json += items_[i];
        }
        json += "}";
        return json;
    }

private:
    std::vector<std::string> items_;

    static std::string escape(const std::string& s) {
        std::string result;
        for (char c : s) {
            switch (c) {
                case '\"': result += "\\\""; break;
                case '\\': result += "\\\\"; break;
                case '\b': result += "\\b"; break;
                case '\f': result += "\\f"; break;
                case '\n': result += "\\n"; break;
                case '\r': result += "\\r"; break;
                case '\t': result += "\\t"; break;
                default:
                    if (c < 0x20) {
                        std::ostringstream oss;
                        oss << "\\u" << std::hex << std::setw(4) << std::setfill('0') << (int)c;
                        result += oss.str();
                    } else {
                        result += c;
                    }
            }
        }
        return result;
    }
};

// Trace Event
struct TraceEvent {
    std::string trace_id;
    std::string span_id;
    std::string parent_span_id;
    int64_t timestamp_ms;
    std::string source;
    std::string component;
    std::string event;
    std::string level;
    std::map<std::string, std::string> data;

    std::string to_json() const {
        JsonBuilder builder;
        builder.add("trace_id", trace_id)
               .add("span_id", span_id)
               .add("timestamp_ms", timestamp_ms)
               .add("source", source)
               .add("component", component)
               .add("event", event)
               .add("level", level);

        if (!parent_span_id.empty()) {
            builder.add("parent_span_id", parent_span_id);
        }

        if (!data.empty()) {
            builder.add_map("data", data);
        }

        return builder.build();
    }
};

// Utility functions
inline int64_t current_timestamp_ms() {
    auto now = std::chrono::system_clock::now();
    auto duration = now.time_since_epoch();
    return std::chrono::duration_cast<std::chrono::milliseconds>(duration).count();
}

inline std::string generate_span_id() {
    static std::random_device rd;
    static std::mt19937_64 gen(rd());
    static std::uniform_int_distribution<uint64_t> dis;
    static std::mutex mtx;

    std::lock_guard<std::mutex> lock(mtx);
    std::ostringstream oss;
    oss << std::hex << std::setw(16) << std::setfill('0') << dis(gen);
    return oss.str();
}

// UDP Transport
class UdpTransport {
public:
    UdpTransport(const std::string& host, int port) : host_(host), port_(port), sock_(-1) {
#ifdef _WIN32
        WSADATA wsaData;
        WSAStartup(MAKEWORD(2, 2), &wsaData);
#endif
    }

    ~UdpTransport() {
        close();
#ifdef _WIN32
        WSACleanup();
#endif
    }

    bool connect() {
        sock_ = socket(AF_INET, SOCK_DGRAM, 0);
        if (sock_ < 0) return false;

        memset(&addr_, 0, sizeof(addr_));
        addr_.sin_family = AF_INET;
        addr_.sin_port = htons(port_);

        // Resolve hostname
        struct hostent* host = gethostbyname(host_.c_str());
        if (!host) {
            close();
            return false;
        }

        memcpy(&addr_.sin_addr, host->h_addr, host->h_length);
        return true;
    }

    bool send(const std::string& message) {
        if (sock_ < 0) return false;

        int sent = sendto(sock_, message.c_str(), message.length(), 0,
                         (struct sockaddr*)&addr_, sizeof(addr_));
        return sent > 0;
    }

    void close() {
        if (sock_ >= 0) {
#ifdef _WIN32
            closesocket(sock_);
#else
            ::close(sock_);
#endif
            sock_ = -1;
        }
    }

private:
    std::string host_;
    int port_;
    int sock_;
    struct sockaddr_in addr_;
};

// HTTP Transport (simple, no external dependencies)
class HttpTransport {
public:
    HttpTransport(const std::string& url) : url_(url) {
        // Parse URL: http://host:port/path
        size_t proto_end = url.find("://");
        if (proto_end != std::string::npos) {
            size_t host_start = proto_end + 3;
            size_t port_start = url.find(':', host_start);
            size_t path_start = url.find('/', host_start);

            if (port_start != std::string::npos && port_start < path_start) {
                host_ = url.substr(host_start, port_start - host_start);
                port_ = std::stoi(url.substr(port_start + 1, path_start - port_start - 1));
            } else {
                host_ = url.substr(host_start, path_start - host_start);
                port_ = 3000;
            }

            if (path_start != std::string::npos) {
                path_ = url.substr(path_start);
            } else {
                path_ = "/status";
            }
        }

#ifdef _WIN32
        WSADATA wsaData;
        WSAStartup(MAKEWORD(2, 2), &wsaData);
#endif
    }

    ~HttpTransport() {
#ifdef _WIN32
        WSACleanup();
#endif
    }

    bool send(const std::string& message) {
        int sock = socket(AF_INET, SOCK_STREAM, 0);
        if (sock < 0) return false;

        struct sockaddr_in addr;
        memset(&addr, 0, sizeof(addr));
        addr.sin_family = AF_INET;
        addr.sin_port = htons(port_);

        struct hostent* host = gethostbyname(host_.c_str());
        if (!host) {
#ifdef _WIN32
            closesocket(sock);
#else
            ::close(sock);
#endif
            return false;
        }

        memcpy(&addr.sin_addr, host->h_addr, host->h_length);

        if (::connect(sock, (struct sockaddr*)&addr, sizeof(addr)) < 0) {
#ifdef _WIN32
            closesocket(sock);
#else
            ::close(sock);
#endif
            return false;
        }

        // URL encode the message
        std::string encoded = url_encode(message);

        // Build HTTP GET request with message in query param
        std::ostringstream request;
        request << "GET " << path_ << "?msg=" << encoded << " HTTP/1.1\r\n"
                << "Host: " << host_ << "\r\n"
                << "Connection: close\r\n"
                << "\r\n";

        std::string req_str = request.str();
        ::send(sock, req_str.c_str(), req_str.length(), 0);

#ifdef _WIN32
        closesocket(sock);
#else
        ::close(sock);
#endif
        return true;
    }

private:
    std::string url_;
    std::string host_;
    std::string path_;
    int port_;

    static std::string url_encode(const std::string& value) {
        std::ostringstream encoded;
        encoded.fill('0');
        encoded << std::hex;

        for (char c : value) {
            if (isalnum(c) || c == '-' || c == '_' || c == '.' || c == '~') {
                encoded << c;
            } else {
                encoded << '%' << std::setw(2) << int((unsigned char)c);
            }
        }

        return encoded.str();
    }
};

// Main Desklog Trace Client
class DesklogTrace {
public:
    enum class Transport {
        HTTP,
        UDP,
        WEBSOCKET  // Not implemented in this simple version
    };

    DesklogTrace(const std::string& server_url, Transport transport = Transport::UDP)
        : transport_type_(transport) {

        if (transport == Transport::UDP) {
            // Parse UDP URL: udp://host:port
            size_t proto_end = server_url.find("://");
            std::string host = "127.0.0.1";
            int port = 9001;

            if (proto_end != std::string::npos) {
                size_t host_start = proto_end + 3;
                size_t port_start = server_url.find(':', host_start);

                if (port_start != std::string::npos) {
                    host = server_url.substr(host_start, port_start - host_start);
                    port = std::stoi(server_url.substr(port_start + 1));
                } else {
                    host = server_url.substr(host_start);
                }
            }

            udp_transport_ = std::make_unique<UdpTransport>(host, port);
            if (!udp_transport_->connect()) {
                // Failed to connect, will fail sends
            }
        } else if (transport == Transport::HTTP) {
            http_transport_ = std::make_unique<HttpTransport>(server_url);
        }
    }

    // Simple trace method
    bool trace(const std::string& trace_id,
               const std::string& source,
               const std::string& component,
               const std::string& event,
               const std::map<std::string, std::string>& data = {},
               const std::string& parent_span_id = "",
               const std::string& level = "info") {

        TraceEvent evt;
        evt.trace_id = trace_id;
        evt.span_id = generate_span_id();
        evt.parent_span_id = parent_span_id;
        evt.timestamp_ms = current_timestamp_ms();
        evt.source = source;
        evt.component = component;
        evt.event = event;
        evt.level = level;
        evt.data = data;

        return send_event(evt);
    }

    // Send raw TraceEvent
    bool send_event(const TraceEvent& event) {
        std::string json = event.to_json();

        if (transport_type_ == Transport::UDP && udp_transport_) {
            return udp_transport_->send(json);
        } else if (transport_type_ == Transport::HTTP && http_transport_) {
            return http_transport_->send(json);
        }

        return false;
    }

private:
    Transport transport_type_;
    std::unique_ptr<UdpTransport> udp_transport_;
    std::unique_ptr<HttpTransport> http_transport_;
};

} // namespace desklog

#endif // DESKLOG_TRACE_HPP
