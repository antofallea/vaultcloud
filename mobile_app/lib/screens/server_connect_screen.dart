import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../models/cloud_models.dart';
import '../providers/cloud_provider.dart';

class ServerConnectScreen extends StatefulWidget {
  const ServerConnectScreen({super.key});

  @override
  State<ServerConnectScreen> createState() => _ServerConnectScreenState();
}

class _ServerConnectScreenState extends State<ServerConnectScreen> {
  final _urlCtrl = TextEditingController(text: 'http://10.88.0.1:8443');
  final _cloudNameCtrl = TextEditingController(text: 'VaultCloud');
  final _adminNameCtrl = TextEditingController(text: 'Admin');
  final _emailCtrl = TextEditingController();
  final _passwordCtrl = TextEditingController();
  final _storagePathCtrl = TextEditingController();
  final _vpnEndpointCtrl = TextEditingController();

  bool _loading = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    final cloud = context.read<CloudProvider>();
    if (cloud.api.baseUrl.isNotEmpty) {
      _urlCtrl.text = cloud.api.baseUrl;
    }
    _preselectDisk(cloud.setupDisks);
  }

  void _preselectDisk(List<DiskInfo> disks) {
    if (_storagePathCtrl.text.isNotEmpty) return;
    for (final d in disks) {
      if (d.canSelect && d.suggestedPath != null) {
        _storagePathCtrl.text = d.suggestedPath!;
        break;
      }
    }
  }

  @override
  void dispose() {
    _urlCtrl.dispose();
    _cloudNameCtrl.dispose();
    _adminNameCtrl.dispose();
    _emailCtrl.dispose();
    _passwordCtrl.dispose();
    _storagePathCtrl.dispose();
    _vpnEndpointCtrl.dispose();
    super.dispose();
  }

  Future<void> _connect() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    final cloud = context.read<CloudProvider>();
    try {
      await cloud.checkServer(_urlCtrl.text.trim());
      _preselectDisk(cloud.setupDisks);
    } catch (e) {
      setState(() => _error = cloud.api.extractError(e));
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _completeSetup() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    final cloud = context.read<CloudProvider>();
    try {
      await cloud.completeSetup(
        name: _cloudNameCtrl.text.trim(),
        adminName: _adminNameCtrl.text.trim(),
        email: _emailCtrl.text.trim(),
        password: _passwordCtrl.text,
        storagePath: _storagePathCtrl.text.trim(),
        vpnEndpoint: _vpnEndpointCtrl.text.trim(),
      );
    } catch (e) {
      setState(() => _error = cloud.api.extractError(e));
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final cloud = context.watch<CloudProvider>();
    return Scaffold(
      appBar: AppBar(
        title: Text(cloud.needsSetup ? 'Configurazione Cloud' : 'Connetti al Cloud'),
        backgroundColor: Colors.transparent,
      ),
      body: SafeArea(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(20),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const Icon(Icons.cloud_done_rounded, size: 64, color: Color(0xFF3B82F6)),
              const SizedBox(height: 12),
              Text(
                cloud.needsSetup ? 'Primo Avvio di VaultCloud' : 'Indirizzo del tuo Server Cloud',
                textAlign: TextAlign.center,
                style: Theme.of(context).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.bold),
              ),
              const SizedBox(height: 8),
              Text(
                cloud.needsSetup
                    ? 'Scegli il disco di archiviazione e crea l\'account amministratore.'
                    : 'Attiva la VPN WireGuard sul telefono e inserisci l\'IP VPN (es. http://10.88.0.1:8443) oppure l\'IP LAN.',
                textAlign: TextAlign.center,
                style: const TextStyle(color: Color(0xFF94A3B8)),
              ),
              const SizedBox(height: 24),
              TextField(
                controller: _urlCtrl,
                decoration: const InputDecoration(
                  labelText: 'URL Server (VPN o LAN)',
                  hintText: 'http://10.88.0.1:8443',
                  prefixIcon: Icon(Icons.dns_rounded),
                ),
                keyboardType: TextInputType.url,
              ),
              const SizedBox(height: 10),
              Wrap(
                spacing: 8,
                children: [
                  ActionChip(
                    label: const Text('VPN 10.88.0.1:8443'),
                    onPressed: () => _urlCtrl.text = 'http://10.88.0.1:8443',
                  ),
                  ActionChip(
                    label: const Text('HTTPS VPN'),
                    onPressed: () => _urlCtrl.text = 'https://10.88.0.1:8443',
                  ),
                ],
              ),
              const SizedBox(height: 16),
              if (!cloud.needsSetup)
                FilledButton.icon(
                  onPressed: _loading ? null : _connect,
                  icon: _loading
                      ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                      : const Icon(Icons.link_rounded),
                  label: const Text('Connetti al Server'),
                  style: FilledButton.styleFrom(padding: const EdgeInsets.symmetric(vertical: 15)),
                ),
              if (cloud.needsSetup) ...[
                const Divider(height: 32),
                TextField(
                  controller: _cloudNameCtrl,
                  decoration: const InputDecoration(labelText: 'Nome Cloud'),
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: _adminNameCtrl,
                  decoration: const InputDecoration(labelText: 'Nome Amministratore'),
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: _emailCtrl,
                  decoration: const InputDecoration(labelText: 'Email Amministratore'),
                  keyboardType: TextInputType.emailAddress,
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: _passwordCtrl,
                  decoration: const InputDecoration(labelText: 'Password (min. 8 caratteri)'),
                  obscureText: true,
                ),
                const SizedBox(height: 18),
                const Text('Seleziona Disco di Archiviazione:', style: TextStyle(fontWeight: FontWeight.bold)),
                const SizedBox(height: 8),
                ...cloud.setupDisks.map((d) => Card(
                      margin: const EdgeInsets.only(bottom: 8),
                      child: ListTile(
                        enabled: d.canSelect,
                        leading: Icon(Icons.storage_rounded,
                            color: _storagePathCtrl.text == d.suggestedPath ? Colors.greenAccent : Colors.blueAccent),
                        title: Text(d.label),
                        subtitle: Text('${d.mountpoint ?? "Non montato"} • Liberi: ${formatBytes(d.freeBytes)}'),
                        trailing: Text(d.fstype.toUpperCase(), style: const TextStyle(fontSize: 12)),
                        onTap: d.canSelect
                            ? () => setState(() => _storagePathCtrl.text = d.suggestedPath!)
                            : null,
                      ),
                    )),
                const SizedBox(height: 8),
                TextField(
                  controller: _storagePathCtrl,
                  decoration: const InputDecoration(labelText: 'Percorso Storage sul Disco'),
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: _vpnEndpointCtrl,
                  decoration: const InputDecoration(
                    labelText: 'Endpoint Pubblico VPN (opzionale)',
                    hintText: 'es. miocloud.duckdns.org',
                  ),
                ),
                const SizedBox(height: 20),
                FilledButton(
                  onPressed: _loading ? null : _completeSetup,
                  style: FilledButton.styleFrom(padding: const EdgeInsets.symmetric(vertical: 15)),
                  child: _loading
                      ? const CircularProgressIndicator(strokeWidth: 2)
                      : const Text('Inizializza Cloud'),
                ),
              ],
              if (_error != null) ...[
                const SizedBox(height: 16),
                Container(
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(
                    color: Colors.red.withAlpha(41),
                    borderRadius: BorderRadius.circular(12),
                  ),
                  child: Text(_error!, style: const TextStyle(color: Colors.redAccent)),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}
