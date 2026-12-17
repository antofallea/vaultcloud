import 'package:flutter/material.dart';

import '../models/cloud_models.dart';
import '../services/api_service.dart';

class CloudProvider extends ChangeNotifier {
  final ApiService api;

  bool initialized = false;
  bool needsSetup = false;
  bool allowRegistration = false;
  String cloudName = 'VaultCloud';
  List<DiskInfo> setupDisks = [];
  UserModel? user;

  CloudProvider(this.api);

  bool get hasServer => api.baseUrl.isNotEmpty;
  bool get isAuthenticated => user != null;

  Future<void> bootstrap() async {
    await api.init();
    if (api.baseUrl.isNotEmpty) {
      try {
        await checkServer(api.baseUrl);
        if (!needsSetup && api.hasToken) {
          user = await api.getMe();
        }
      } catch (_) {
        // Server might be unreachable until VPN is connected
      }
    }
    initialized = true;
    notifyListeners();
  }

  Future<void> checkServer(String url) async {
    await api.setServerUrl(url);
    final status = await api.getSetupStatus();
    needsSetup = status['needs_setup'] == true;
    allowRegistration = status['allow_registration'] == true;
    cloudName = (status['cloud_name'] ?? 'VaultCloud').toString();
    setupDisks = (status['disks'] as List? ?? [])
        .map((e) => DiskInfo.fromJson(Map<String, dynamic>.from(e as Map)))
        .toList();
    notifyListeners();
  }

  Future<void> completeSetup({
    required String name,
    required String adminName,
    required String email,
    required String password,
    required String storagePath,
    String vpnEndpoint = '',
  }) async {
    await api.initializeCloud(
      cloudName: name,
      adminName: adminName,
      email: email,
      password: password,
      storagePath: storagePath,
      vpnEndpoint: vpnEndpoint,
    );
    needsSetup = false;
    cloudName = name;
    user = await api.getMe();
    notifyListeners();
  }

  Future<void> login(String email, String password) async {
    user = await api.login(email, password);
    cloudName = user!.cloudName;
    notifyListeners();
  }

  Future<void> register(String email, String password, String displayName) async {
    user = await api.register(email, password, displayName);
    cloudName = user!.cloudName;
    notifyListeners();
  }

  Future<void> refreshMe() async {
    user = await api.getMe();
    cloudName = user!.cloudName;
    notifyListeners();
  }

  Future<void> logout() async {
    await api.logout();
    user = null;
    notifyListeners();
  }

  Future<void> disconnectServer() async {
    await api.logout();
    user = null;
    await api.setServerUrl('');
    notifyListeners();
  }
}
