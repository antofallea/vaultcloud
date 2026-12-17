class UserModel {
  final String id;
  final String email;
  final String displayName;
  final String role;
  final int quotaBytes;
  final int usedBytes;
  final String cloudName;

  const UserModel({
    required this.id,
    required this.email,
    required this.displayName,
    required this.role,
    required this.quotaBytes,
    required this.usedBytes,
    required this.cloudName,
  });

  bool get isAdmin => role == 'admin';

  factory UserModel.fromJson(Map<String, dynamic> json) {
    return UserModel(
      id: (json['id'] ?? '').toString(),
      email: (json['email'] ?? '').toString(),
      displayName: (json['display_name'] ?? '').toString(),
      role: (json['role'] ?? 'user').toString(),
      quotaBytes: (json['effective_quota_bytes'] ?? json['quota_bytes'] ?? 0) as int,
      usedBytes: (json['used_bytes'] ?? 0) as int,
      cloudName: (json['cloud_name'] ?? 'VaultCloud').toString(),
    );
  }
}

class CloudFolder {
  final String id;
  final String? parentId;
  final String name;
  final String createdAt;

  const CloudFolder({
    required this.id,
    this.parentId,
    required this.name,
    required this.createdAt,
  });

  factory CloudFolder.fromJson(Map<String, dynamic> json) {
    return CloudFolder(
      id: (json['id'] ?? '').toString(),
      parentId: json['parent_id']?.toString(),
      name: (json['name'] ?? '').toString(),
      createdAt: (json['created_at'] ?? '').toString(),
    );
  }
}

class CloudFile {
  final String id;
  final String? folderId;
  final String originalName;
  final String mimeType;
  final String category;
  final int sizeBytes;
  final String storageRoot;
  final bool isFavorite;
  final bool isTrashed;
  final bool hasThumbnail;
  final String downloadUrl;
  final String streamUrl;
  final String? thumbnailUrl;
  final String createdAt;

  const CloudFile({
    required this.id,
    this.folderId,
    required this.originalName,
    required this.mimeType,
    required this.category,
    required this.sizeBytes,
    required this.storageRoot,
    required this.isFavorite,
    required this.isTrashed,
    required this.hasThumbnail,
    required this.downloadUrl,
    required this.streamUrl,
    this.thumbnailUrl,
    required this.createdAt,
  });

  bool get isPhoto => category == 'photo';
  bool get isVideo => category == 'video';

  factory CloudFile.fromJson(Map<String, dynamic> json) {
    return CloudFile(
      id: (json['id'] ?? '').toString(),
      folderId: json['folder_id']?.toString(),
      originalName: (json['original_name'] ?? '').toString(),
      mimeType: (json['mime_type'] ?? 'application/octet-stream').toString(),
      category: (json['category'] ?? 'other').toString(),
      sizeBytes: (json['size_bytes'] ?? 0) as int,
      storageRoot: (json['storage_root'] ?? '').toString(),
      isFavorite: json['is_favorite'] == true || json['is_favorite'] == 1,
      isTrashed: json['is_trashed'] == true || json['is_trashed'] == 1,
      hasThumbnail: json['has_thumbnail'] == true,
      downloadUrl: (json['download_url'] ?? '').toString(),
      streamUrl: (json['stream_url'] ?? '').toString(),
      thumbnailUrl: json['thumbnail_url']?.toString(),
      createdAt: (json['created_at'] ?? '').toString(),
    );
  }
}

class DiskInfo {
  final String device;
  final String label;
  final String model;
  final String fstype;
  final String? mountpoint;
  final String? suggestedPath;
  final int totalBytes;
  final int usedBytes;
  final int freeBytes;
  final double usedPercent;
  final bool writable;
  final bool mounted;
  final bool isActive;

  const DiskInfo({
    required this.device,
    required this.label,
    required this.model,
    required this.fstype,
    this.mountpoint,
    this.suggestedPath,
    required this.totalBytes,
    required this.usedBytes,
    required this.freeBytes,
    required this.usedPercent,
    required this.writable,
    required this.mounted,
    required this.isActive,
  });

  bool get canSelect => mounted && writable && suggestedPath != null;

  factory DiskInfo.fromJson(Map<String, dynamic> json) {
    return DiskInfo(
      device: (json['device'] ?? '').toString(),
      label: (json['label'] ?? 'Disco').toString(),
      model: (json['model'] ?? '').toString(),
      fstype: (json['fstype'] ?? '').toString(),
      mountpoint: json['mountpoint']?.toString(),
      suggestedPath: json['suggested_path']?.toString(),
      totalBytes: (json['total_bytes'] ?? 0) as int,
      usedBytes: (json['used_bytes'] ?? 0) as int,
      freeBytes: (json['free_bytes'] ?? 0) as int,
      usedPercent: (json['used_percent'] as num?)?.toDouble() ?? 0.0,
      writable: json['writable'] == true,
      mounted: json['mounted'] == true,
      isActive: json['is_active'] == true,
    );
  }
}

class VpnPeer {
  final String id;
  final String name;
  final String clientIp;
  final String publicKey;
  final String tunnelMode;
  final bool isActive;
  final String configUrl;
  final String qrUrl;
  final String? clientConfig;

  const VpnPeer({
    required this.id,
    required this.name,
    required this.clientIp,
    required this.publicKey,
    required this.tunnelMode,
    required this.isActive,
    required this.configUrl,
    required this.qrUrl,
    this.clientConfig,
  });

  factory VpnPeer.fromJson(Map<String, dynamic> json) {
    return VpnPeer(
      id: (json['id'] ?? '').toString(),
      name: (json['name'] ?? '').toString(),
      clientIp: (json['client_ip'] ?? '').toString(),
      publicKey: (json['public_key'] ?? '').toString(),
      tunnelMode: (json['tunnel_mode'] ?? 'split').toString(),
      isActive: json['is_active'] == true || json['is_active'] == 1,
      configUrl: (json['config_url'] ?? '').toString(),
      qrUrl: (json['qr_url'] ?? '').toString(),
      clientConfig: json['client_config']?.toString(),
    );
  }
}

class VpnStatus {
  final bool enabled;
  final String interfaceName;
  final bool wgToolsInstalled;
  final bool interfaceUp;
  final String serverIp;
  final String subnet;
  final int listenPort;
  final String publicEndpoint;
  final String cloudVpnUrl;
  final String cloudLanUrl;
  final String serverPublicKey;

  const VpnStatus({
    required this.enabled,
    required this.interfaceName,
    required this.wgToolsInstalled,
    required this.interfaceUp,
    required this.serverIp,
    required this.subnet,
    required this.listenPort,
    required this.publicEndpoint,
    required this.cloudVpnUrl,
    required this.cloudLanUrl,
    required this.serverPublicKey,
  });

  factory VpnStatus.fromJson(Map<String, dynamic> json) {
    return VpnStatus(
      enabled: json['enabled'] == true,
      interfaceName: (json['interface_name'] ?? 'wg0').toString(),
      wgToolsInstalled: json['wg_tools_installed'] == true,
      interfaceUp: json['interface_up'] == true,
      serverIp: (json['server_ip'] ?? '10.88.0.1').toString(),
      subnet: (json['subnet'] ?? '10.88.0.0/24').toString(),
      listenPort: (json['listen_port'] ?? 51820) as int,
      publicEndpoint: (json['public_endpoint'] ?? '').toString(),
      cloudVpnUrl: (json['cloud_vpn_url'] ?? '').toString(),
      cloudLanUrl: (json['cloud_lan_url'] ?? '').toString(),
      serverPublicKey: (json['server_public_key'] ?? '').toString(),
    );
  }
}

String formatBytes(int bytes) {
  if (bytes <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  double val = bytes.toDouble();
  int i = 0;
  while (val >= 1024 && i < units.length - 1) {
    val /= 1024;
    i++;
  }
  return '${val.toStringAsFixed(i == 0 ? 0 : 1)} ${units[i]}';
}
