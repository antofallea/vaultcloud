import 'dart:io';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:path_provider/path_provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../models/cloud_models.dart';

class ApiService {
  static const _kServerUrl = 'vc_server_url';
  static const _kAccessToken = 'vc_access_token';
  static const _kRefreshToken = 'vc_refresh_token';
  static const int chunkThresholdBytes = 10 * 1024 * 1024; // 10 MB
  static const int chunkSizeBytes = 8 * 1024 * 1024; // 8 MB

  final FlutterSecureStorage _secureStorage = const FlutterSecureStorage();
  late final Dio _dio;

  String _baseUrl = '';
  String _accessToken = '';
  String _refreshToken = '';

  String get baseUrl => _baseUrl;
  String get accessToken => _accessToken;
  bool get hasToken => _accessToken.isNotEmpty;

  ApiService() {
    _dio = Dio(
      BaseOptions(
        connectTimeout: const Duration(seconds: 15),
        receiveTimeout: const Duration(minutes: 5),
        sendTimeout: const Duration(minutes: 10),
      ),
    );

    _dio.interceptors.add(
      InterceptorsWrapper(
        onRequest: (options, handler) {
          if (_accessToken.isNotEmpty) {
            options.headers['Authorization'] = 'Bearer $_accessToken';
          }
          handler.next(options);
        },
        onError: (error, handler) async {
          final isAuthEndpoint = error.requestOptions.path.contains('/api/auth/login') ||
              error.requestOptions.path.contains('/api/auth/refresh');
          if (error.response?.statusCode == 401 && !isAuthEndpoint && _refreshToken.isNotEmpty) {
            final refreshed = await _tryRefreshToken();
            if (refreshed) {
              error.requestOptions.headers['Authorization'] = 'Bearer $_accessToken';
              final response = await _dio.fetch(error.requestOptions);
              return handler.resolve(response);
            }
          }
          handler.next(error);
        },
      ),
    );
  }

  Future<void> init() async {
    final prefs = await SharedPreferences.getInstance();
    _baseUrl = (prefs.getString(_kServerUrl) ?? '').trim();
    if (_baseUrl.isNotEmpty) {
      _dio.options.baseUrl = _baseUrl;
    }
    _accessToken = await _secureStorage.read(key: _kAccessToken) ?? '';
    _refreshToken = await _secureStorage.read(key: _kRefreshToken) ?? '';
  }

  Future<void> setServerUrl(String url) async {
    var clean = url.trim();
    final prefs = await SharedPreferences.getInstance();
    if (clean.isEmpty) {
      _baseUrl = '';
      _dio.options.baseUrl = '';
      await prefs.remove(_kServerUrl);
      return;
    }
    if (clean.endsWith('/')) {
      clean = clean.substring(0, clean.length - 1);
    }
    if (!clean.startsWith('http://') && !clean.startsWith('https://')) {
      clean = 'http://$clean';
    }
    _baseUrl = clean;
    _dio.options.baseUrl = clean;
    await prefs.setString(_kServerUrl, clean);
  }

  Future<void> saveTokens(String access, String refresh) async {
    _accessToken = access;
    _refreshToken = refresh;
    await _secureStorage.write(key: _kAccessToken, value: access);
    await _secureStorage.write(key: _kRefreshToken, value: refresh);
  }

  Future<void> clearTokens() async {
    _accessToken = '';
    _refreshToken = '';
    await _secureStorage.delete(key: _kAccessToken);
    await _secureStorage.delete(key: _kRefreshToken);
  }

  String fullMediaUrl(String relativePath) {
    final sep = relativePath.contains('?') ? '&' : '?';
    return '$_baseUrl$relativePath${sep}token=${Uri.encodeQueryComponent(_accessToken)}';
  }

  Map<String, String> get authHeaders => {
        if (_accessToken.isNotEmpty) 'Authorization': 'Bearer $_accessToken',
      };

  Future<bool> _tryRefreshToken() async {
    try {
      final res = await Dio(BaseOptions(baseUrl: _baseUrl)).post(
        '/api/auth/refresh',
        data: {'refresh_token': _refreshToken},
      );
      final newAccess = res.data['access_token']?.toString() ?? '';
      if (newAccess.isNotEmpty) {
        _accessToken = newAccess;
        await _secureStorage.write(key: _kAccessToken, value: newAccess);
        return true;
      }
    } catch (_) {
      await clearTokens();
    }
    return false;
  }

  String extractError(Object err) {
    if (err is DioException) {
      final data = err.response?.data;
      if (data is Map && data['detail'] != null) {
        return data['detail'].toString();
      }
      if (err.type == DioExceptionType.connectionTimeout ||
          err.type == DioExceptionType.connectionError) {
        return 'Impossibile connettersi al server. Verifica che la VPN WireGuard sia attiva.';
      }
      return err.message ?? 'Errore di rete';
    }
    return err.toString();
  }

  // --- Setup & Auth ---
  Future<Map<String, dynamic>> getSetupStatus() async {
    final res = await _dio.get('/api/setup/status');
    return Map<String, dynamic>.from(res.data as Map);
  }

  Future<Map<String, dynamic>> initializeCloud({
    required String cloudName,
    required String adminName,
    required String email,
    required String password,
    required String storagePath,
    String vpnEndpoint = '',
    int vpnPort = 51820,
  }) async {
    final res = await _dio.post('/api/setup/initialize', data: {
      'cloud_name': cloudName,
      'admin_name': adminName,
      'admin_email': email,
      'admin_password': password,
      'storage_path': storagePath,
      'vpn_public_endpoint': vpnEndpoint,
      'vpn_listen_port': vpnPort,
    });
    final data = Map<String, dynamic>.from(res.data as Map);
    await saveTokens(data['access_token'].toString(), data['refresh_token'].toString());
    return data;
  }

  Future<UserModel> login(String email, String password) async {
    final res = await _dio.post('/api/auth/login', data: {
      'email': email,
      'password': password,
      'device_name': 'VaultCloud Flutter (${Platform.operatingSystem})',
    });
    await saveTokens(res.data['access_token'].toString(), res.data['refresh_token'].toString());
    return getMe();
  }

  Future<UserModel> register(String email, String password, String displayName) async {
    final res = await _dio.post('/api/auth/register', data: {
      'email': email,
      'password': password,
      'display_name': displayName,
      'device_name': 'VaultCloud Flutter (${Platform.operatingSystem})',
    });
    await saveTokens(res.data['access_token'].toString(), res.data['refresh_token'].toString());
    return getMe();
  }

  Future<UserModel> getMe() async {
    final res = await _dio.get('/api/auth/me');
    return UserModel.fromJson(Map<String, dynamic>.from(res.data as Map));
  }

  Future<void> logout() async {
    try {
      await _dio.post('/api/auth/logout', data: {'refresh_token': _refreshToken});
    } catch (_) {}
    await clearTokens();
  }

  Future<void> changePassword(String currentPassword, String newPassword) async {
    await _dio.post('/api/auth/change-password', data: {
      'current_password': currentPassword,
      'new_password': newPassword,
    });
  }

  // --- Files & Gallery ---
  Future<({List<CloudFolder> folders, List<CloudFile> files, List<Map<String, String>> breadcrumbs})>
      listFiles({
    String? folderId,
    String? category,
    String? search,
    bool favorites = false,
    bool trashed = false,
  }) async {
    final params = <String, dynamic>{};
    if (folderId != null) params['folder_id'] = folderId;
    if (category != null) params['category'] = category;
    if (search != null && search.isNotEmpty) params['search'] = search;
    if (favorites) params['favorites'] = true;
    if (trashed) params['trashed'] = true;

    final res = await _dio.get('/api/files', queryParameters: params);
    final data = Map<String, dynamic>.from(res.data as Map);
    final folders = (data['folders'] as List? ?? [])
        .map((e) => CloudFolder.fromJson(Map<String, dynamic>.from(e as Map)))
        .toList();
    final files = (data['files'] as List? ?? [])
        .map((e) => CloudFile.fromJson(Map<String, dynamic>.from(e as Map)))
        .toList();
    final breadcrumbs = (data['breadcrumbs'] as List? ?? [])
        .map((e) => {
              'id': (e['id'] ?? '').toString(),
              'name': (e['name'] ?? '').toString(),
            })
        .toList();
    return (folders: folders, files: files, breadcrumbs: breadcrumbs);
  }

  Future<CloudFolder> createFolder(String name, {String? parentId}) async {
    final res = await _dio.post('/api/files/folders', data: {
      'name': name,
      if (parentId != null) 'parent_id': parentId,
    });
    return CloudFolder.fromJson(Map<String, dynamic>.from(res.data as Map));
  }

  Future<void> deleteFolder(String folderId) async {
    await _dio.delete('/api/files/folders/$folderId');
  }

  Future<CloudFile> uploadFile(
    File file, {
    String? folderId,
    void Function(double progress)? onProgress,
  }) async {
    final fileSize = await file.length();
    final fileName = file.path.split(Platform.pathSeparator).last;

    if (fileSize > chunkThresholdBytes) {
      return _uploadChunked(file, fileName, fileSize, folderId: folderId, onProgress: onProgress);
    }

    final formData = FormData.fromMap({
      'file': await MultipartFile.fromFile(file.path, filename: fileName),
      if (folderId != null) 'folder_id': folderId,
    });
    final res = await _dio.post(
      '/api/files/upload',
      data: formData,
      onSendProgress: (sent, total) {
        if (total > 0 && onProgress != null) onProgress(sent / total);
      },
    );
    return CloudFile.fromJson(Map<String, dynamic>.from(res.data as Map));
  }

  Future<CloudFile> _uploadChunked(
    File file,
    String fileName,
    int totalSize, {
    String? folderId,
    void Function(double progress)? onProgress,
  }) async {
    final totalChunks = (totalSize / chunkSizeBytes).ceil();
    final initRes = await _dio.post('/api/files/upload/init', data: {
      'filename': fileName,
      'mime_type': 'application/octet-stream',
      'total_size': totalSize,
      'total_chunks': totalChunks,
      if (folderId != null) 'folder_id': folderId,
    });
    final uploadId = initRes.data['upload_id'].toString();

    final raf = await file.open();
    try {
      for (int idx = 0; idx < totalChunks; idx++) {
        final remaining = totalSize - (idx * chunkSizeBytes);
        final length = remaining < chunkSizeBytes ? remaining : chunkSizeBytes;
        final bytes = await raf.read(length);
        final form = FormData.fromMap({
          'chunk': MultipartFile.fromBytes(bytes, filename: 'part-$idx'),
        });
        await _dio.put(
          '/api/files/upload/$uploadId/chunk',
          queryParameters: {'chunk_index': idx},
          data: form,
        );
        if (onProgress != null) onProgress(((idx + 1) / totalChunks) * 0.96);
      }
    } finally {
      await raf.close();
    }

    final completeRes = await _dio.post('/api/files/upload/$uploadId/complete');
    if (onProgress != null) onProgress(1.0);
    return CloudFile.fromJson(Map<String, dynamic>.from(completeRes.data as Map));
  }

  Future<CloudFile> toggleFavorite(CloudFile file) async {
    final res = await _dio.patch('/api/files/${file.id}', data: {
      'is_favorite': !file.isFavorite,
    });
    return CloudFile.fromJson(Map<String, dynamic>.from(res.data as Map));
  }

  Future<void> deleteFile(String fileId, {bool permanent = false}) async {
    await _dio.delete('/api/files/$fileId', queryParameters: {'permanent': permanent});
  }

  Future<void> restoreFile(String fileId) async {
    await _dio.post('/api/files/$fileId/restore');
  }

  Future<void> emptyTrash() async {
    await _dio.post('/api/files/trash/empty');
  }

  Future<File> downloadFileToCache(CloudFile file) async {
    final dir = await getTemporaryDirectory();
    final safeName = file.originalName.replaceAll(RegExp(r'[/\\]'), '_');
    final target = File('${dir.path}${Platform.pathSeparator}$safeName');
    await _dio.download('/api/files/${file.id}/download', target.path);
    return target;
  }

  // --- Disks ---
  Future<({String activePath, List<DiskInfo> disks})> getDisks() async {
    final res = await _dio.get('/api/disks');
    final data = Map<String, dynamic>.from(res.data as Map);
    final disks = (data['disks'] as List? ?? [])
        .map((e) => DiskInfo.fromJson(Map<String, dynamic>.from(e as Map)))
        .toList();
    return (activePath: (data['active_path'] ?? '').toString(), disks: disks);
  }

  Future<Map<String, dynamic>> selectDisk(String path, {bool migrateExisting = false}) async {
    final res = await _dio.post('/api/disks/select', data: {
      'path': path,
      'migrate_existing': migrateExisting,
    });
    return Map<String, dynamic>.from(res.data as Map);
  }

  // --- VPN WireGuard ---
  Future<VpnStatus> getVpnStatus() async {
    final res = await _dio.get('/api/vpn/status');
    return VpnStatus.fromJson(Map<String, dynamic>.from(res.data as Map));
  }

  Future<List<VpnPeer>> getVpnPeers() async {
    final res = await _dio.get('/api/vpn/peers');
    return (res.data as List)
        .map((e) => VpnPeer.fromJson(Map<String, dynamic>.from(e as Map)))
        .toList();
  }

  Future<VpnPeer> createVpnPeer(String name, {String tunnelMode = 'split'}) async {
    final res = await _dio.post('/api/vpn/peers', data: {
      'name': name,
      'tunnel_mode': tunnelMode,
    });
    return VpnPeer.fromJson(Map<String, dynamic>.from(res.data as Map));
  }

  Future<void> toggleVpnPeer(String peerId) async {
    await _dio.patch('/api/vpn/peers/$peerId/toggle');
  }

  Future<void> deleteVpnPeer(String peerId) async {
    await _dio.delete('/api/vpn/peers/$peerId');
  }

  Future<String> getVpnPeerConfig(String peerId) async {
    final res = await _dio.get<String>(
      '/api/vpn/peers/$peerId/config',
      options: Options(responseType: ResponseType.plain),
    );
    return res.data ?? '';
  }

  Future<Uint8List> getVpnPeerQrBytes(String peerId) async {
    final res = await _dio.get<List<int>>(
      '/api/vpn/peers/$peerId/qr',
      options: Options(responseType: ResponseType.bytes),
    );
    return Uint8List.fromList(res.data ?? []);
  }

  Future<void> updateVpnConfig(Map<String, dynamic> patch) async {
    await _dio.put('/api/vpn/config', data: patch);
  }

  // --- Full Settings ---
  Future<Map<String, dynamic>> getSettings() async {
    final res = await _dio.get('/api/settings');
    return Map<String, dynamic>.from(res.data as Map);
  }

  Future<Map<String, dynamic>> updateSettings(Map<String, dynamic> patch) async {
    final res = await _dio.put('/api/settings', data: patch);
    return Map<String, dynamic>.from(res.data as Map);
  }
}
