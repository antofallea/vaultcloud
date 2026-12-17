import 'dart:io';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:share_plus/share_plus.dart';

import '../models/cloud_models.dart';
import '../providers/cloud_provider.dart';
import 'gallery_screen.dart';

class FilesScreen extends StatefulWidget {
  const FilesScreen({super.key});

  @override
  State<FilesScreen> createState() => _FilesScreenState();
}

class _FilesScreenState extends State<FilesScreen> {
  String? _currentFolderId;
  bool _showTrash = false;
  String _search = '';
  bool _loading = true;
  double? _uploadProgress;

  List<CloudFolder> _folders = [];
  List<CloudFile> _files = [];
  List<Map<String, String>> _breadcrumbs = [];

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() => _loading = true);
    final api = context.read<CloudProvider>().api;
    try {
      final res = await api.listFiles(
        folderId: _showTrash ? null : _currentFolderId,
        search: _search.isEmpty ? null : _search,
        trashed: _showTrash,
      );
      if (mounted) {
        setState(() {
          _folders = res.folders;
          _files = res.files;
          _breadcrumbs = res.breadcrumbs;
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

  Future<void> _pickAndUploadFiles() async {
    final res = await FilePicker.platform.pickFiles(allowMultiple: true);
    if (res == null || res.files.isEmpty) return;

    final api = context.read<CloudProvider>().api;
    int uploaded = 0;
    for (final pf in res.files) {
      if (pf.path == null) continue;
      setState(() => _uploadProgress = 0.0);
      try {
        await api.uploadFile(
          File(pf.path!),
          folderId: _showTrash ? null : _currentFolderId,
          onProgress: (p) {
            if (mounted) setState(() => _uploadProgress = p);
          },
        );
        uploaded++;
      } catch (e) {
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(api.extractError(e))));
        }
      }
    }
    if (mounted) {
      setState(() => _uploadProgress = null);
      if (uploaded > 0) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('$uploaded file caricati!')));
        _load();
      }
    }
  }

  Future<void> _createFolderDialog() async {
    final ctrl = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Nuova Cartella'),
        content: TextField(
          controller: ctrl,
          autofocus: true,
          decoration: const InputDecoration(hintText: 'Nome cartella'),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Annulla')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Crea')),
        ],
      ),
    );
    if (ok == true && ctrl.text.trim().isNotEmpty) {
      final api = context.read<CloudProvider>().api;
      try {
        await api.createFolder(ctrl.text.trim(), parentId: _currentFolderId);
        _load();
      } catch (e) {
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(api.extractError(e))));
        }
      }
    }
  }

  IconData _categoryIcon(String cat) {
    switch (cat) {
      case 'photo':
        return Icons.image_rounded;
      case 'video':
        return Icons.movie_rounded;
      case 'audio':
        return Icons.audiotrack_rounded;
      case 'document':
        return Icons.description_rounded;
      default:
        return Icons.insert_drive_file_rounded;
    }
  }

  @override
  Widget build(BuildContext context) {
    final api = context.read<CloudProvider>().api;

    return Scaffold(
      appBar: AppBar(
        title: Text(_showTrash ? 'Cestino' : 'File & Cartelle'),
        actions: [
          if (!_showTrash)
            IconButton(
              icon: const Icon(Icons.create_new_folder_outlined),
              tooltip: 'Nuova Cartella',
              onPressed: _createFolderDialog,
            ),
          IconButton(
            icon: Icon(_showTrash ? Icons.folder_open : Icons.delete_outline),
            tooltip: _showTrash ? 'Torna ai File' : 'Cestino',
            onPressed: () {
              setState(() {
                _showTrash = !_showTrash;
                _currentFolderId = null;
              });
              _load();
            },
          ),
          if (_showTrash)
            IconButton(
              icon: const Icon(Icons.delete_forever, color: Colors.redAccent),
              tooltip: 'Svuota Cestino',
              onPressed: () async {
                await api.emptyTrash();
                _load();
              },
            ),
        ],
      ),
      floatingActionButton: _showTrash
          ? null
          : FloatingActionButton.extended(
              onPressed: _pickAndUploadFiles,
              icon: const Icon(Icons.upload_file_rounded),
              label: const Text('Carica File'),
            ),
      body: Column(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(12, 8, 12, 6),
            child: TextField(
              decoration: const InputDecoration(
                hintText: 'Cerca file...',
                prefixIcon: Icon(Icons.search),
                isDense: true,
              ),
              onChanged: (v) {
                _search = v.trim();
                _load();
              },
            ),
          ),
          if (_uploadProgress != null) LinearProgressIndicator(value: _uploadProgress),
          if (!_showTrash && _breadcrumbs.isNotEmpty)
            SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 4),
              child: Row(
                children: [
                  ActionChip(
                    label: const Text('Root'),
                    onPressed: () {
                      setState(() => _currentFolderId = null);
                      _load();
                    },
                  ),
                  for (final b in _breadcrumbs) ...[
                    const Padding(
                      padding: EdgeInsets.symmetric(horizontal: 4),
                      child: Icon(Icons.chevron_right, size: 16),
                    ),
                    ActionChip(
                      label: Text(b['name'] ?? ''),
                      onPressed: () {
                        setState(() => _currentFolderId = b['id']);
                        _load();
                      },
                    ),
                  ],
                ],
              ),
            ),
          Expanded(
            child: _loading
                ? const Center(child: CircularProgressIndicator())
                : (_folders.isEmpty && _files.isEmpty)
                    ? const Center(
                        child: Text('Nessun file qui.', style: TextStyle(color: Color(0xFF94A3B8))),
                      )
                    : RefreshIndicator(
                        onRefresh: _load,
                        child: ListView(
                          padding: const EdgeInsets.only(bottom: 90),
                          children: [
                            ..._folders.map(
                              (folder) => ListTile(
                                leading: const Icon(Icons.folder_rounded, color: Colors.amber),
                                title: Text(folder.name),
                                onTap: () {
                                  setState(() => _currentFolderId = folder.id);
                                  _load();
                                },
                                trailing: IconButton(
                                  icon: const Icon(Icons.delete_outline, color: Colors.redAccent),
                                  onPressed: () async {
                                    await api.deleteFolder(folder.id);
                                    _load();
                                  },
                                ),
                              ),
                            ),
                            ..._files.map(
                              (file) => ListTile(
                                leading: Icon(_categoryIcon(file.category), color: Colors.lightBlueAccent),
                                title: Text(file.originalName, maxLines: 1, overflow: TextOverflow.ellipsis),
                                subtitle: Text('${formatBytes(file.sizeBytes)} • ${file.category}'),
                                onTap: () async {
                                  if (file.isPhoto || file.isVideo) {
                                    await Navigator.push(
                                      context,
                                      MaterialPageRoute(builder: (_) => MediaViewerScreen(file: file)),
                                    );
                                    _load();
                                  } else {
                                    final local = await api.downloadFileToCache(file);
                                    await Share.shareXFiles([XFile(local.path)], text: file.originalName);
                                  }
                                },
                                trailing: _showTrash
                                    ? Row(
                                        mainAxisSize: MainAxisSize.min,
                                        children: [
                                          IconButton(
                                            icon: const Icon(Icons.restore, color: Colors.greenAccent),
                                            onPressed: () async {
                                              await api.restoreFile(file.id);
                                              _load();
                                            },
                                          ),
                                          IconButton(
                                            icon: const Icon(Icons.delete_forever, color: Colors.redAccent),
                                            onPressed: () async {
                                              await api.deleteFile(file.id, permanent: true);
                                              _load();
                                            },
                                          ),
                                        ],
                                      )
                                    : PopupMenuButton<String>(
                                        onSelected: (action) async {
                                          if (action == 'fav') {
                                            await api.toggleFavorite(file);
                                            _load();
                                          } else if (action == 'share') {
                                            final local = await api.downloadFileToCache(file);
                                            await Share.shareXFiles([XFile(local.path)], text: file.originalName);
                                          } else if (action == 'delete') {
                                            await api.deleteFile(file.id);
                                            _load();
                                          }
                                        },
                                        itemBuilder: (_) => [
                                          PopupMenuItem(
                                            value: 'fav',
                                            child: Text(file.isFavorite ? 'Rimuovi Preferito' : 'Aggiungi a Preferiti'),
                                          ),
                                          const PopupMenuItem(value: 'share', child: Text('Scarica / Condividi')),
                                          const PopupMenuItem(value: 'delete', child: Text('Sposta nel Cestino')),
                                        ],
                                      ),
                              ),
                            ),
                          ],
                        ),
                      ),
          ),
        ],
      ),
    );
  }
}
