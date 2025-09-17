using System;
using System.Net;
using System.Net.Http;
using System.Net.Sockets;
using System.Net.WebSockets;
using System.Text;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;

namespace DesklogSDK
{
    public class DesklogClient : IDisposable
    {
        private readonly string _host;
        private readonly int _httpPort;
        private readonly int _udpPort;
        private readonly HttpClient _httpClient;
        private ClientWebSocket _webSocket;
        private CancellationTokenSource _webSocketCancellationTokenSource;
        private bool _disposed = false;

        public DesklogClient(string host = "127.0.0.1", int httpPort = 3000, int udpPort = 3001)
        {
            _host = host;
            _httpPort = httpPort;
            _udpPort = udpPort;
            
            _httpClient = new HttpClient
            {
                Timeout = TimeSpan.FromSeconds(30)
            };
        }

        public async Task<bool> SendUdpPacketAsync(byte[] data)
        {
            try
            {
                using (var udpClient = new UdpClient())
                {
                    var endpoint = new IPEndPoint(IPAddress.Parse(_host), _udpPort);
                    await udpClient.SendAsync(data, data.Length, endpoint);
                    return true;
                }
            }
            catch (Exception ex)
            {
                Console.WriteLine($"UDP send error: {ex.Message}");
                return false;
            }
        }

        public bool SendUdpPacket(byte[] data)
        {
            try
            {
                using (var udpClient = new UdpClient())
                {
                    var endpoint = new IPEndPoint(IPAddress.Parse(_host), _udpPort);
                    udpClient.Send(data, data.Length, endpoint);
                    return true;
                }
            }
            catch (Exception ex)
            {
                Console.WriteLine($"UDP send error: {ex.Message}");
                return false;
            }
        }

        public async Task<bool> SetupWebSocketAsync()
        {
            try
            {
                if (_webSocket != null)
                {
                    await TeardownWebSocketAsync();
                }

                _webSocket = new ClientWebSocket();
                _webSocketCancellationTokenSource = new CancellationTokenSource();
                
                var uri = new Uri($"ws://{_host}:{_httpPort}/ws");
                await _webSocket.ConnectAsync(uri, _webSocketCancellationTokenSource.Token);
                
                // Start receive loop in background
                _ = Task.Run(async () => await WebSocketReceiveLoop());
                
                return _webSocket.State == WebSocketState.Open;
            }
            catch (Exception ex)
            {
                Console.WriteLine($"WebSocket setup error: {ex.Message}");
                return false;
            }
        }

        public async Task<bool> TeardownWebSocketAsync()
        {
            try
            {
                if (_webSocket != null)
                {
                    _webSocketCancellationTokenSource?.Cancel();
                    
                    if (_webSocket.State == WebSocketState.Open)
                    {
                        await _webSocket.CloseAsync(WebSocketCloseStatus.NormalClosure, 
                                                   "Closing connection", 
                                                   CancellationToken.None);
                    }
                    
                    _webSocket.Dispose();
                    _webSocket = null;
                }
                
                _webSocketCancellationTokenSource?.Dispose();
                _webSocketCancellationTokenSource = null;
                
                return true;
            }
            catch (Exception ex)
            {
                Console.WriteLine($"WebSocket teardown error: {ex.Message}");
                return false;
            }
        }

        public async Task<bool> SendWebSocketMessageAsync(string message)
        {
            try
            {
                if (_webSocket?.State != WebSocketState.Open)
                {
                    return false;
                }

                var messageBytes = Encoding.UTF8.GetBytes(message);
                var buffer = new ArraySegment<byte>(messageBytes);
                
                await _webSocket.SendAsync(buffer, WebSocketMessageType.Text, true, 
                                         _webSocketCancellationTokenSource.Token);
                
                return true;
            }
            catch (Exception ex)
            {
                Console.WriteLine($"WebSocket send error: {ex.Message}");
                return false;
            }
        }

        private async Task WebSocketReceiveLoop()
        {
            var buffer = new byte[1024 * 4];
            
            try
            {
                while (_webSocket?.State == WebSocketState.Open && 
                       !_webSocketCancellationTokenSource.Token.IsCancellationRequested)
                {
                    var result = await _webSocket.ReceiveAsync(
                        new ArraySegment<byte>(buffer), 
                        _webSocketCancellationTokenSource.Token);
                    
                    if (result.MessageType == WebSocketMessageType.Text)
                    {
                        var message = Encoding.UTF8.GetString(buffer, 0, result.Count);
                        OnWebSocketMessageReceived?.Invoke(message);
                    }
                    else if (result.MessageType == WebSocketMessageType.Close)
                    {
                        break;
                    }
                }
            }
            catch (OperationCanceledException)
            {
                // Expected when cancellation is requested
            }
            catch (Exception ex)
            {
                Console.WriteLine($"WebSocket receive error: {ex.Message}");
            }
        }

        public event Action<string> OnWebSocketMessageReceived;

        public async Task<HttpResponseMessage> SendHttpMessageAsync(string endpoint = "/status", 
                                                                   HttpMethod method = null, 
                                                                   object data = null)
        {
            try
            {
                method = method ?? HttpMethod.Get;
                var url = $"http://{_host}:{_httpPort}{endpoint}";
                
                HttpRequestMessage request = new HttpRequestMessage(method, url);
                
                if (data != null && (method == HttpMethod.Post || method == HttpMethod.Put))
                {
                    var jsonData = JsonSerializer.Serialize(data);
                    request.Content = new StringContent(jsonData, Encoding.UTF8, "application/json");
                }
                
                var response = await _httpClient.SendAsync(request);
                return response;
            }
            catch (Exception ex)
            {
                Console.WriteLine($"HTTP request error: {ex.Message}");
                return null;
            }
        }

        public HttpResponseMessage SendHttpMessage(string endpoint = "/status", 
                                                 HttpMethod method = null, 
                                                 object data = null)
        {
            return SendHttpMessageAsync(endpoint, method, data).GetAwaiter().GetResult();
        }

        public async Task<T> ReceiveHttpMessageAsync<T>(string endpoint = "/status")
        {
            try
            {
                var response = await SendHttpMessageAsync(endpoint, HttpMethod.Get);
                if (response?.IsSuccessStatusCode == true)
                {
                    var jsonContent = await response.Content.ReadAsStringAsync();
                    return JsonSerializer.Deserialize<T>(jsonContent);
                }
                return default(T);
            }
            catch (Exception ex)
            {
                Console.WriteLine($"HTTP receive error: {ex.Message}");
                return default(T);
            }
        }

        public T ReceiveHttpMessage<T>(string endpoint = "/status")
        {
            return ReceiveHttpMessageAsync<T>(endpoint).GetAwaiter().GetResult();
        }

        public async Task<string> ReceiveHttpMessageAsync(string endpoint = "/status")
        {
            try
            {
                var response = await SendHttpMessageAsync(endpoint, HttpMethod.Get);
                if (response?.IsSuccessStatusCode == true)
                {
                    return await response.Content.ReadAsStringAsync();
                }
                return null;
            }
            catch (Exception ex)
            {
                Console.WriteLine($"HTTP receive error: {ex.Message}");
                return null;
            }
        }

        public string ReceiveHttpMessage(string endpoint = "/status")
        {
            return ReceiveHttpMessageAsync(endpoint).GetAwaiter().GetResult();
        }

        public void Dispose()
        {
            Dispose(true);
            GC.SuppressFinalize(this);
        }

        protected virtual void Dispose(bool disposing)
        {
            if (!_disposed && disposing)
            {
                TeardownWebSocketAsync().GetAwaiter().GetResult();
                _httpClient?.Dispose();
                _disposed = true;
            }
        }
    }
}