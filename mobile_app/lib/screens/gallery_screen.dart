import 'dart:io';

import 'package:cached_network_image/cached_network_image.dart';
import 'package:chewie/chewie.dart';
import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';
import 'package:provider/provider.dart';
import 'package:share_plus/share_plus.dart' show Share;
import 'package:video_player/video_player.dart';

import '../models/cloud_models.dart';
import '../providers/cloud_provider.dart';

class GalleryScreen extends StatefulWidget {
  const GalleryScreen({super.key});

  @override
  State<GalleryScreen> createState() => _GalleryScreenState();
}

class _GalleryScreenState extends State<GalleryScreen> {
  final ImagePicker _picker = ImagePicker();
  String _filter = 'photo,video';
  List<CloudFile> _items = [];
  bool _loading = true;
  double? _uploadProgress;
  String _uploadLabel = '';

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
        category: _filter == 'favorites' ? null : _filter,
        favorites: _filter == 'favorites',
      );
      if (mounted) setState(() => _items = res.files);
    } catch (e) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(api.extractError(e))));
      }
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Future<void> _uploadMedia({required bool isVideo}) async {
    final api = context.read<CloudProvider>().api;
    final List<File> chosen = [];
    if (isVideo) {
      final XFile? vid = await _picker.pickVideo(source: ImageSource.gallery);
      if (vid != null) chosen.add(File(vid.path));
    } else {
      final List<XFile> imgs = await _picker.pickMultiImage();
      for (final x in imgs) {
        chosen.add(File(x.path));
      }
    }
    if (chosen.isEmpty) return;

    int ok = 0;
    for (int i = 0; i < chosen.length; i++) {
      final file = chosen[i];
      setState(() {
        _uploadLabel = 'Caricamento ${i + 1}/${chosen.length}...';
        _uploadProgress = 0.0;
      });
      try {
        await api.uploadFile(file, onProgress: (p) {
          if (mounted) setState(() => _uploadProgress = p);
        });
        ok++;
      } catch (e) {
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(api.extractError(e))));
        }
      }
    }

    if (mounted) {
      setState(() {
        _uploadProgress = null;
        _uploadLabel = '';
      });
      if (ok > 0) {
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text('$ok media salvati nel cloud!')));
        _load();
      }
    }
  }

  void _showUploadSheet() {
    showModalBottomSheet(
      context: context,
      builder: (ctx) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            ListTile(
              leading: const Icon(Icons.photo_library_rounded),
              title: const Text('Carica Foto dalla Galleria'),
              onTap: () {
                Navigator.pop(ctx);
                _uploadMedia(isVideo: false);
              },
            ),
            ListTile(
              leading: const Icon(Icons.videocam_rounded),
              title: const Text('Carica Video dalla Galleria'),
              onTap: () {
                Navigator.pop(ctx);
                _uploadMedia(isVideo: true);
              },
            ),
            ListTile(
              leading: const Icon(Icons.camera_alt_rounded),
              title: const Text('Scatta Foto con Fotocamera'),
              onTap: () async {
                Navigator.pop(ctx);
                final x = await _picker.pickImage(source: ImageSource.camera);
                if (x == null) return;
                final api = context.read<CloudProvider>().api;
                setState(() {
                  _uploadLabel = 'Caricamento foto...';
                  _uploadProgress = 0.0;
                });
                try {
                  await api.uploadFile(File(x.path), onProgress: (p) {
                    if (mounted) setState(() => _uploadProgress = p);
                  });
                  _load();
                } finally {
                  if (mounted) setState(() => _uploadProgress = null);
                }
              },
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final cloud = context.watch<CloudProvider>();
    final api = cloud.api;

    return Scaffold(
      appBar: AppBar(
        title: Text(cloud.cloudName),
        actions: [
          IconButton(icon: const Icon(Icons.refresh), onPressed: _load),
        ],
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: _showUploadSheet,
        icon: const Icon(Icons.cloud_upload_rounded),
        label: const Text('Carica'),
      ),
      body: Column(
        children: [
          if (_uploadProgress != null)
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 8, 16, 4),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text('$_uploadLabel ${(_uploadProgress! * 100).round()}%'),
                  const SizedBox(height: 4),
                  LinearProgressIndicator(value: _uploadProgress),
                ],
              ),
            ),
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
            child: Row(
              children: [
                _chip('Foto & Video', 'photo,video'),
                const SizedBox(width: 8),
                _chip('Solo Foto', 'photo'),
                const SizedBox(width: 8),
                _chip('Solo Video', 'video'),
                const SizedBox(width: 8),
                _chip('★ Preferiti', 'favorites'),
              ],
            ),
          ),
          Expanded(
            child: _loading
                ? const Center(child: CircularProgressIndicator())
                : _items.isEmpty
                    ? const Center(
                        child: Text('Nessuna foto o video.\nTocca "Carica" per iniziare.',
                            textAlign: TextAlign.center, style: TextStyle(color: Color(0xFF94A3B8))),
                      )
                    : RefreshIndicator(
                        onRefresh: _load,
                        child: GridView.builder(
                          padding: const EdgeInsets.all(6),
                          gridDelegate: const SliverGridDelegateWithFixedCrossAxisCount(
                            crossAxisCount: 3,
                            crossAxisSpacing: 4,
                            mainAxisSpacing: 4,
                          ),
                          itemCount: _items.length,
                          itemBuilder: (context, idx) {
                            final item = _items[idx];
                            return GestureDetector(
                              onTap: () async {
                                await Navigator.push(
                                  context,
                                  MaterialPageRoute(builder: (_) => MediaViewerScreen(file: item)),
                                );
                                _load();
                              },
                              child: ClipRRect(
                                borderRadius: BorderRadius.circular(10),
                                child: Stack(
                                  fit: StackFit.expand,
                                  children: [
                                    if (item.isPhoto)
                                      CachedNetworkImage(
                                        imageUrl: api.fullMediaUrl(item.thumbnailUrl ?? item.streamUrl),
                                        fit: BoxFit.cover,
                                        placeholder: (_, __) => Container(color: const Color(0xFF16203A)),
                                        errorWidget: (_, __, ___) => const Icon(Icons.broken_image),
                                      )
                                    else
                                      Container(
                                        color: const Color(0xFF1E293B),
                                        child: Column(
                                          mainAxisAlignment: MainAxisAlignment.center,
                                          children: [
                                            const Icon(Icons.play_circle_fill, size: 40, color: Colors.white70),
                                            const SizedBox(height: 4),
                                            Padding(
                                              padding: const EdgeInsets.symmetric(horizontal: 6),
                                              child: Text(
                                                item.originalName,
                                                maxLines: 1,
                                                overflow: TextOverflow.ellipsis,
                                                style: const TextStyle(fontSize: 11),
                                              ),
                                            ),
                                          ],
                                        ),
                                      ),
                                    if (item.isVideo)
                                      const Positioned(
                                        top: 6,
                                        right: 6,
                                        child: Icon(Icons.videocam, size: 18, color: Colors.white),
                                      ),
                                    if (item.isFavorite)
                                      const Positioned(
                                        top: 6,
                                        left: 6,
                                        child: Icon(Icons.star, size: 18, color: Colors.amber),
                                      ),
                                  ],
                                ),
                              ),
                            );
                          },
                        ),
                      ),
          ),
        ],
      ),
    );
  }

  Widget _chip(String label, String value) {
    return ChoiceChip(
      label: Text(label),
      selected: _filter == value,
      onSelected: (_) {
        setState(() => _filter = value);
        _load();
      },
    );
  }
}

class MediaViewerScreen extends StatefulWidget {
  final CloudFile file;
  const MediaViewerScreen({super.key, required this.file});

  @override
  State<MediaViewerScreen> createState() => _MediaViewerScreenState();
}

class _MediaViewerScreenState extends State<MediaViewerScreen> {
  late CloudFile _file;
  VideoPlayerController? _videoController;
  ChewieController? _chewieController;

  @override
  void initState() {
    super.initState();
    _file = widget.file;
    if (_file.isVideo) {
      _initVideo();
    }
  }

  Future<void> _initVideo() async {
    final api = context.read<CloudProvider>().api;
    final url = api.fullMediaUrl(_file.streamUrl);
    _videoController = VideoPlayerController.networkUrl(Uri.parse(url));
    await _videoController!.initialize();
    _chewieController = ChewieController(
      videoPlayerController: _videoController!,
      autoPlay: true,
      looping: false,
    );
    if (mounted) setState(() {});
  }

  @override
  void dispose() {
    _chewieController?.dispose();
    _videoController?.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final api = context.read<CloudProvider>().api;
    return Scaffold(
      backgroundColor: Colors.black,
      appBar: AppBar(
        backgroundColor: Colors.black87,
        title: Text(_file.originalName, overflow: TextOverflow.ellipsis),
        actions: [
          IconButton(
            icon: Icon(_file.isFavorite ? Icons.star : Icons.star_border, color: Colors.amber),
            onPressed: () async {
              final updated = await api.toggleFavorite(_file);
              if (mounted) setState(() => _file = updated);
            },
          ),
          IconButton(
            icon: const Icon(Icons.share_rounded),
            onPressed: () async {
              final localFile = await api.downloadFileToCache(_file);
              await Share.shareXFiles([XFile(localFile.path)], text: _file.originalName);
            },
          ),
          IconButton(
            icon: const Icon(Icons.delete_outline, color: Colors.redAccent),
            onPressed: () async {
              await api.deleteFile(_file.id);
              if (mounted) Navigator.pop(context);
            },
          ),
        ],
      ),
      body: Center(
        child: _file.isPhoto
            ? InteractiveViewer(
                child: CachedNetworkImage(
                  imageUrl: api.fullMediaUrl(_file.streamUrl),
                  fit: BoxFit.contain,
                  placeholder: (_, __) => const CircularProgressIndicator(),
                ),
              )
            : _file.isVideo
                ? (_chewieController != null
                    ? Chewie(controller: _chewieController!)
                    : const CircularProgressIndicator())
                : Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      const Icon(Icons.insert_drive_file_rounded, size: 72),
                      const SizedBox(height: 12),
                      Text('${_file.originalName} (${formatBytes(_file.sizeBytes)})'),
                    ],
                  ),
      ),
    );
  }
}
