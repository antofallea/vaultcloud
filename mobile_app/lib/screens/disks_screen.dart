import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../models/cloud_models.dart';
import '../providers/cloud_provider.dart';

class DisksScreen extends StatefulWidget {
  const DisksScreen({super.key});

  @override
  State<DisksScreen> createState() => _DisksScreenState();
}

class _DisksScreenState extends State<DisksScreen> {
  String _activePath = '';
  List<DiskInfo> _disks = [];
  bool _loading = true;
  bool _migrate = false;
  final _customPathCtrl = TextEditingController();

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _customPathCtrl.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    setState(() => _loading = true);
    final api = context.read<CloudProvider>().api;
    try {
      final res = await api.getDisks();
      if (mounted) {
        setState(() {
          _activePath = res.activePath;
          _disks = res.disks;
          _customPathCtrl.text = res.activePath;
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

  Future<void> _activatePath(String path) async {
    final api = context.read<CloudProvider>().api;
    try {
      final res = await api.selectDisk(path, migrateExisting: _migrate);
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Disco attivo aggiornato: ${res['active_path']}')),
        );
        _load();
      }
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(api.extractError(e))));
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final isAdmin = context.watch<CloudProvider>().user?.isAdmin ?? false;
    return Scaffold(
      appBar: AppBar(
        title: const Text('Scelta Disco Storage'),
        actions: [
          IconButton(icon: const Icon(Icons.refresh), onPressed: _load),
        ],
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : RefreshIndicator(
              onRefresh: _load,
              child: ListView(
                padding: const EdgeInsets.all(16),
                children: [
                  Card(
                    child: Padding(
                      padding: const EdgeInsets.all(14),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          const Text('Percorso Attivo:', style: TextStyle(color: Color(0xFF94A3B8), fontSize: 12)),
                          const SizedBox(height: 4),
                          Text(_activePath, style: const TextStyle(fontWeight: FontWeight.bold, color: Color(0xFF38BDF8))),
                        ],
                      ),
                    ),
                  ),
                  const SizedBox(height: 14),
                  ..._disks.map((d) => Card(
                        margin: const EdgeInsets.only(bottom: 10),
                        shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(14),
                          side: BorderSide(
                            color: d.isActive ? Colors.greenAccent : Colors.white.withAlpha(26),
                            width: d.isActive ? 2 : 1,
                          ),
                        ),
                        child: Padding(
                          padding: const EdgeInsets.all(14),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Row(
                                mainAxisAlignment: MainAxisAlignment.spaceBetween,
                                children: [
                                  Expanded(
                                    child: Text(d.label, style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 16)),
                                  ),
                                  Chip(
                                    label: Text(d.isActive
                                        ? 'ATTIVO'
                                        : (d.canSelect ? 'DISPONIBILE' : 'NON SCRIVIBILE')),
                                  ),
                                ],
                              ),
                              Text('${d.device} • ${d.mountpoint ?? "Non montato"} (${d.fstype})',
                                  style: const TextStyle(color: Color(0xFF94A3B8), fontSize: 12)),
                              const SizedBox(height: 8),
                              LinearProgressIndicator(value: (d.usedPercent / 100.0).clamp(0.0, 1.0)),
                              const SizedBox(height: 6),
                              Text('Liberi: ${formatBytes(d.freeBytes)} / ${formatBytes(d.totalBytes)}',
                                  style: const TextStyle(fontSize: 12)),
                              if (isAdmin && d.canSelect && !d.isActive) ...[
                                const SizedBox(height: 8),
                                Align(
                                  alignment: Alignment.centerRight,
                                  child: FilledButton.tonal(
                                    onPressed: () => _activatePath(d.suggestedPath!),
                                    child: const Text('Usa questo Disco'),
                                  ),
                                ),
                              ],
                            ],
                          ),
                        ),
                      )),
                  if (isAdmin) ...[
                    const SizedBox(height: 12),
                    Card(
                      child: Padding(
                        padding: const EdgeInsets.all(16),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            const Text('Percorso Personalizzato', style: TextStyle(fontWeight: FontWeight.bold)),
                            const SizedBox(height: 10),
                            TextField(
                              controller: _customPathCtrl,
                              decoration: const InputDecoration(labelText: 'Percorso sul server'),
                            ),
                            CheckboxListTile(
                              contentPadding: EdgeInsets.zero,
                              value: _migrate,
                              onChanged: (v) => setState(() => _migrate = v ?? false),
                              title: const Text('Migra i file esistenti sul nuovo disco', style: TextStyle(fontSize: 13)),
                            ),
                            FilledButton(
                              onPressed: () => _activatePath(_customPathCtrl.text.trim()),
                              child: const Text('Applica Percorso'),
                            ),
                          ],
                        ),
                      ),
                    ),
                  ],
                ],
              ),
            ),
    );
  }
}
