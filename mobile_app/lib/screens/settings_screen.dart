import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../models/cloud_models.dart';
import '../providers/cloud_provider.dart';

class SettingsScreen extends StatefulWidget {
  const SettingsScreen({super.key});

  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  final _cloudNameCtrl = TextEditingController();
  final _maxUploadCtrl = TextEditingController();
  final _defaultQuotaCtrl = TextEditingController();
  final _minPwCtrl = TextEditingController();
  final _currPwCtrl = TextEditingController();
  final _newPwCtrl = TextEditingController();

  bool _allowRegistration = false;
  bool _autoOrganize = false;
  bool _genThumbs = true;
  bool _loading = false;

  @override
  void initState() {
    super.initState();
    _loadSettings();
  }

  @override
  void dispose() {
    _cloudNameCtrl.dispose();
    _maxUploadCtrl.dispose();
    _defaultQuotaCtrl.dispose();
    _minPwCtrl.dispose();
    _currPwCtrl.dispose();
    _newPwCtrl.dispose();
    super.dispose();
  }

  Future<void> _loadSettings() async {
    final cloud = context.read<CloudProvider>();
    if (!(cloud.user?.isAdmin ?? false)) return;
    setState(() => _loading = true);
    try {
      final cfg = await cloud.api.getSettings();
      if (!mounted) return;
      setState(() {
        _cloudNameCtrl.text = (cfg['server']?['cloud_name'] ?? 'VaultCloud').toString();
        _maxUploadCtrl.text = (cfg['storage']?['max_upload_mb'] ?? 4096).toString();
        _defaultQuotaCtrl.text = (cfg['storage']?['default_user_quota_gb'] ?? 0).toString();
        _autoOrganize = cfg['storage']?['auto_organize_media'] == true;
        _allowRegistration = cfg['auth']?['allow_registration'] == true;
        _minPwCtrl.text = (cfg['auth']?['min_password_length'] ?? 8).toString();
        _genThumbs = cfg['media']?['generate_thumbnails'] != false;
      });
    } catch (_) {
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _saveSettings() async {
    final cloud = context.read<CloudProvider>();
    try {
      await cloud.api.updateSettings({
        'server': {'cloud_name': _cloudNameCtrl.text.trim()},
        'storage': {
          'max_upload_mb': int.tryParse(_maxUploadCtrl.text) ?? 4096,
          'default_user_quota_gb': double.tryParse(_defaultQuotaCtrl.text) ?? 0.0,
          'auto_organize_media': _autoOrganize,
        },
        'auth': {
          'allow_registration': _allowRegistration,
          'min_password_length': int.tryParse(_minPwCtrl.text) ?? 8,
        },
        'media': {
          'generate_thumbnails': _genThumbs,
        },
      });
      await cloud.refreshMe();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Impostazioni salvate!')),
        );
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(cloud.api.extractError(e))));
      }
    }
  }

  Future<void> _changePassword() async {
    final cloud = context.read<CloudProvider>();
    try {
      await cloud.api.changePassword(_currPwCtrl.text, _newPwCtrl.text);
      _currPwCtrl.clear();
      _newPwCtrl.clear();
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(content: Text('Password aggiornata! Accedi nuovamente.')),
        );
        await cloud.logout();
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(cloud.api.extractError(e))));
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final cloud = context.watch<CloudProvider>();
    final user = cloud.user;

    return Scaffold(
      appBar: AppBar(title: const Text('Impostazioni & Account')),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          if (user != null)
            Card(
              child: ListTile(
                leading: const CircleAvatar(child: Icon(Icons.person)),
                title: Text(user.displayName.isNotEmpty ? user.displayName : user.email),
                subtitle: Text('${user.email}\nUsato: ${formatBytes(user.usedBytes)} • Ruolo: ${user.role}'),
                isThreeLine: true,
              ),
            ),
          if (user?.isAdmin == true) ...[
            const SizedBox(height: 14),
            Card(
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: _loading
                    ? const Center(child: CircularProgressIndicator())
                    : Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          const Text('Configurazione Cloud',
                              style: TextStyle(fontWeight: FontWeight.bold, fontSize: 16)),
                          const SizedBox(height: 12),
                          TextField(
                            controller: _cloudNameCtrl,
                            decoration: const InputDecoration(labelText: 'Nome Cloud'),
                          ),
                          const SizedBox(height: 10),
                          TextField(
                            controller: _maxUploadCtrl,
                            keyboardType: TextInputType.number,
                            decoration: const InputDecoration(labelText: 'Upload Massimo (MB)'),
                          ),
                          const SizedBox(height: 10),
                          TextField(
                            controller: _defaultQuotaCtrl,
                            keyboardType: const TextInputType.numberWithOptions(decimal: true),
                            decoration: const InputDecoration(labelText: 'Quota Default Utente (GB, 0 = illimitata)'),
                          ),
                          const SizedBox(height: 10),
                          TextField(
                            controller: _minPwCtrl,
                            keyboardType: TextInputType.number,
                            decoration: const InputDecoration(labelText: 'Lunghezza Minima Password'),
                          ),
                          SwitchListTile(
                            contentPadding: EdgeInsets.zero,
                            value: _autoOrganize,
                            onChanged: (v) => setState(() => _autoOrganize = v),
                            title: const Text('Auto-organizza foto/video per YYYY-MM'),
                          ),
                          SwitchListTile(
                            contentPadding: EdgeInsets.zero,
                            value: _allowRegistration,
                            onChanged: (v) => setState(() => _allowRegistration = v),
                            title: const Text('Consenti registrazione nuovi utenti'),
                          ),
                          SwitchListTile(
                            contentPadding: EdgeInsets.zero,
                            value: _genThumbs,
                            onChanged: (v) => setState(() => _genThumbs = v),
                            title: const Text('Genera miniature foto automatiche'),
                          ),
                          const SizedBox(height: 8),
                          FilledButton(
                            onPressed: _saveSettings,
                            child: const Text('Salva Configurazione'),
                          ),
                        ],
                      ),
              ),
            ),
          ],
          const SizedBox(height: 14),
          Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  const Text('Cambia Password', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 16)),
                  const SizedBox(height: 10),
                  TextField(
                    controller: _currPwCtrl,
                    obscureText: true,
                    decoration: const InputDecoration(labelText: 'Password Attuale'),
                  ),
                  const SizedBox(height: 10),
                  TextField(
                    controller: _newPwCtrl,
                    obscureText: true,
                    decoration: const InputDecoration(labelText: 'Nuova Password'),
                  ),
                  const SizedBox(height: 12),
                  FilledButton.tonal(
                    onPressed: _changePassword,
                    child: const Text('Aggiorna Password'),
                  ),
                ],
              ),
            ),
          ),
          const SizedBox(height: 16),
          OutlinedButton.icon(
            onPressed: () => cloud.logout(),
            icon: const Icon(Icons.logout, color: Colors.redAccent),
            label: const Text('Esci dall\'Account', style: TextStyle(color: Colors.redAccent)),
          ),
          const SizedBox(height: 8),
          TextButton(
            onPressed: () => cloud.disconnectServer(),
            child: const Text('Disconnetti e cambia indirizzo server'),
          ),
        ],
      ),
    );
  }
}
