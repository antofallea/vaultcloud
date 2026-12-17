import 'dart:io';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:path_provider/path_provider.dart';
import 'package:provider/provider.dart';
import 'package:share_plus/share_plus.dart';

import '../models/cloud_models.dart';
import '../providers/cloud_provider.dart';

class VpnScreen extends StatefulWidget {
  const VpnScreen({super.key});

  @override
  State<VpnScreen> createState() => _VpnScreenState();
}

class _VpnScreenState extends State<VpnScreen> {
  VpnStatus? _status;
  List<VpnPeer> _peers = [];
  bool _loading = true;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() => _loading = true);
    final api = context.read<CloudProvider>().api;
    try {
      final results = await Future.wait([api.getVpnStatus(), api.getVpnPeers()]);
      if (mounted) {
        setState(() {
          _status = results[0] as VpnStatus;
          _peers = results[1] as List<VpnPeer>;
        });
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(api.extractError(e))));
      }
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _createPeerDialog() async {
    final nameCtrl = TextEditingController();
    String tunnelMode = 'split';
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setLocal) => AlertDialog(
          title: const Text('Nuovo Dispositivo VPN'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              TextField(
                controller: nameCtrl,
                decoration: const InputDecoration(labelText: 'Nome dispositivo (es. Il mio Telefono)'),
              ),
              const SizedBox(height: 12),
              DropdownButtonFormField<String>(
                value: tunnelMode,
                decoration: const InputDecoration(labelText: 'Modalità Tunnel'),
                items: const [
                  DropdownMenuItem(value: 'split', child: Text('Split Tunnel (solo Cloud)')),
                  DropdownMenuItem(value: 'full', child: Text('Full Tunnel (tutto il traffico)')),
                ],
                onChanged: (v) => setLocal(() => tunnelMode = v ?? 'split'),
              ),
            ],
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Annulla')),
            FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Genera')),
          ],
        ),
      ),
    );
    if (ok == true && nameCtrl.text.trim().isNotEmpty) {
      final api = context.read<CloudProvider>().api;
      try {
        final peer = await api.createVpnPeer(nameCtrl.text.trim(), tunnelMode: tunnelMode);
        await _load();
        if (mounted) _showQrDialog(peer);
      } catch (e) {
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(api.extractError(e))));
        }
      }
    }
  }

  Future<void> _showQrDialog(VpnPeer peer) async {
    final api = context.read<CloudProvider>().api;
    Uint8List? qrBytes;
    try {
      qrBytes = await api.getVpnPeerQrBytes(peer.id);
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(api.extractError(e))));
      }
      return;
    }

    if (!mounted) return;
    showDialog(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('VPN: ${peer.name}'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Container(
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(color: Colors.white, borderRadius: BorderRadius.circular(14)),
              child: Image.memory(qrBytes!, width: 220, height: 220),
            ),
            const SizedBox(height: 12),
            Text(
              'IP VPN: ${peer.clientIp}\nScansiona con l\'app WireGuard oppure esporta il file .conf direttamente su questo telefono.',
              textAlign: TextAlign.center,
              style: const TextStyle(fontSize: 12, color: Color(0xFF94A3B8)),
            ),
          ],
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Chiudi')),
          FilledButton.icon(
            icon: const Icon(Icons.share),
            label: const Text('Esporta .conf'),
            onPressed: () => _exportPeerConf(peer),
          ),
        ],
      ),
    );
  }

  Future<void> _exportPeerConf(VpnPeer peer) async {
    final api = context.read<CloudProvider>().api;
    try {
      final conf = await api.getVpnPeerConfig(peer.id);
      final dir = await getTemporaryDirectory();
      final safeName = peer.name.replaceAll(RegExp(r'[^a-zA-Z0-9_-]'), '_');
      final file = File('${dir.path}${Platform.pathSeparator}$safeName.conf');
      await file.writeAsString(conf);
      await Share.shareXFiles([XFile(file.path)], text: 'Profilo WireGuard VaultCloud (${peer.name})');
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(api.extractError(e))));
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final api = context.read<CloudProvider>().api;
    return Scaffold(
      appBar: AppBar(
        title: const Text('VPN WireGuard'),
        actions: [
          IconButton(icon: const Icon(Icons.refresh), onPressed: _load),
        ],
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: _createPeerDialog,
        icon: const Icon(Icons.add_moderator_rounded),
        label: const Text('Nuovo Dispositivo'),
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : RefreshIndicator(
              onRefresh: _load,
              child: ListView(
                padding: const EdgeInsets.fromLTRB(16, 12, 16, 90),
                children: [
                  if (_status != null)
                    Card(
                      child: Padding(
                        padding: const EdgeInsets.all(16),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Row(
                              mainAxisAlignment: MainAxisAlignment.spaceBetween,
                              children: [
                                Text('Server WireGuard (${_status!.interfaceName})',
                                    style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 16)),
                                Chip(
                                  label: Text(_status!.interfaceUp ? 'ATTIVA' : 'INATTIVA'),
                                  backgroundColor: _status!.interfaceUp
                                      ? Colors.green.withAlpha(64)
                                      : Colors.orange.withAlpha(64),
                                ),
                              ],
                            ),
                            const SizedBox(height: 8),
                            Text('URL Cloud via VPN: ${_status!.cloudVpnUrl}',
                                style: const TextStyle(color: Color(0xFF38BDF8))),
                            Text('Subnet: ${_status!.subnet} • Porta UDP: ${_status!.listenPort}',
                                style: const TextStyle(color: Color(0xFF94A3B8), fontSize: 13)),
                            if (_status!.publicEndpoint.isNotEmpty)
                              Text('Endpoint Pubblico: ${_status!.publicEndpoint}',
                                  style: const TextStyle(color: Color(0xFF94A3B8), fontSize: 13)),
                          ],
                        ),
                      ),
                    ),
                  const SizedBox(height: 16),
                  const Text('Dispositivi Autorizzati',
                      style: TextStyle(fontWeight: FontWeight.bold, fontSize: 16)),
                  const SizedBox(height: 8),
                  if (_peers.isEmpty)
                    const Card(
                      child: Padding(
                        padding: EdgeInsets.all(16),
                        child: Text('Nessun dispositivo configurato. Crea un profilo per ottenere il QR code WireGuard.'),
                      ),
                    ),
                  ..._peers.map(
                    (p) => Card(
                      margin: const EdgeInsets.only(bottom: 10),
                      child: ListTile(
                        leading: Icon(
                          Icons.smartphone_rounded,
                          color: p.isActive ? Colors.greenAccent : Colors.grey,
                        ),
                        title: Text(p.name),
                        subtitle: Text('${p.clientIp} • ${p.tunnelMode == "full" ? "Full Tunnel" : "Split Tunnel"}'),
                        trailing: Wrap(
                          spacing: 4,
                          children: [
                            IconButton(
                              icon: const Icon(Icons.qr_code_2_rounded),
                              tooltip: 'Mostra QR',
                              onPressed: () => _showQrDialog(p),
                            ),
                            IconButton(
                              icon: const Icon(Icons.share_rounded),
                              tooltip: 'Esporta .conf',
                              onPressed: () => _exportPeerConf(p),
                            ),
                            IconButton(
                              icon: const Icon(Icons.delete_outline, color: Colors.redAccent),
                              tooltip: 'Revoca',
                              onPressed: () async {
                                await api.deleteVpnPeer(p.id);
                                _load();
                              },
                            ),
                          ],
                        ),
                      ),
                    ),
                  ),
                ],
              ),
            ),
    );
  }
}
