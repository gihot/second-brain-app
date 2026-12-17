import 'package:flutter/foundation.dart';
import 'package:hive_flutter/hive_flutter.dart';
import 'package:uuid/uuid.dart';
import '../models/chat_message_model.dart';
import '../models/note_codec.dart';
import '../models/note_model.dart';
import '../services/api_service.dart';
import '../services/cache_service.dart';

class ChatProvider extends ChangeNotifier {
  Box<ChatMessage>? _box;
  List<ChatMessage> _cachedMessages = const [];
  bool _typing = false;
  bool _disposed = false;
  String? _error;
  String? _wingScope;
  ParaCategory? _folderScope;

  List<ChatMessage> get messages => _cachedMessages;
  bool get typing => _typing;
  String? get error => _error;
  String? get wingScope => _wingScope;
  ParaCategory? get folderScope => _folderScope;

  void _refreshCache() {
    if (_box == null || !_box!.isOpen) {
      _cachedMessages = const [];
      return;
    }
    final list = _box!.values.toList()
      ..sort((a, b) => a.timestamp.compareTo(b.timestamp));
    _cachedMessages = List.unmodifiable(list);
  }

  void setWingScope(String? wing) {
    _wingScope = wing;
    notifyListeners();
  }

  void setFolderScope(ParaCategory? folder) {
    _folderScope = folder;
    notifyListeners();
  }

  Future<void> init() async {
    if (!Hive.isAdapterRegistered(4)) {
      Hive.registerAdapter(ChatMessageAdapter());
    }
    final workspace = CacheService.instance.workspaceId ?? 'local-device';
    final boxName = 'chat_history_$workspace';
    final opened = await Hive.openBox<ChatMessage>(boxName);
    if (_disposed) {
      if (opened.isOpen) await opened.close();
      return;
    }
    _box = opened;
    _refreshCache();
    notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    final box = _box;
    _box = null;
    if (box != null && box.isOpen) {
      box.close();
    }
    super.dispose();
  }

  Future<void> sendMessage(
    String text, {
    List<Map<String, dynamic>> notes = const [],
  }) async {
    if (text.trim().isEmpty || _typing || _disposed) return;
    final now = DateTime.now();

    final userMsg = ChatMessage(
      id: const Uuid().v4(),
      role: 'user',
      content: text.trim(),
      agentName: 'auto',
      timestamp: now,
    );
    await _box?.put(userMsg.id, userMsg);
    if (_disposed) return;
    _refreshCache();

    _typing = true;
    _error = null;
    notifyListeners();

    final response = await ApiService.instance.invokeAgent(
      'auto',
      text.trim(),
      context: {
        if (_wingScope != null) 'collection_scope': _wingScope,
        if (_folderScope != null) 'folder_scope': folderToServer(_folderScope!),
      },
    );
    if (_disposed) return;

    _typing = false;

    if (response == null) {
      _error = 'Server nicht erreichbar. Prüfe deine Verbindung.';
      notifyListeners();
      return;
    }

    final content =
        response['content'] as String? ?? response['metadata']?.toString() ?? '…';
    final intent = response['intent'] as String? ?? 'search';
    final label = switch (intent) {
      'connections' => 'Verknüpfungen',
      'overview' => 'Überblick',
      _ => 'Suche',
    };

    final agentMsg = ChatMessage(
      id: const Uuid().v4(),
      role: 'agent',
      content: content.trim().isEmpty ? '(keine Antwort)' : content.trim(),
      agentName: label,
      timestamp: DateTime.now(),
    );
    await _box?.put(agentMsg.id, agentMsg);
    if (_disposed) return;
    _refreshCache();
    notifyListeners();
  }

  Future<void> clearHistory() async {
    await _box?.clear();
    if (_disposed) return;
    _refreshCache();
    notifyListeners();
  }
}
