import 'dart:convert';
import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;
import '../models/auth_session.dart';
import '../models/note_codec.dart';
import '../models/note_model.dart';

/// HTTP client for the Second Brain Cloud Bridge.
/// All calls fail gracefully — callers should handle null returns as "offline".
class ApiService {
  static ApiService? _instance;
  ApiService._();
  static ApiService get instance => _instance ??= ApiService._();

  static const _storage = FlutterSecureStorage();
  static const _tokenKey = 'api_token';
  static const _profileKey = 'vault_profile';

  // Server URL is a build-time constant — that's not a secret, just a
  // deployment detail. Updating the URL means a new release.
  static const _kServerBaseUrl = String.fromEnvironment(
    'API_BASE_URL',
    defaultValue: 'https://second-brain-app-production-dcee.up.railway.app',
  );

  /// Set by [AuthProvider] so the api layer can trigger logout on any 401.
  void Function()? onUnauthorized;

  /// J5 (Plan v2): Single Source of Truth. ApiService hält den Token
  /// NICHT selbst — es ruft diesen Callback, der `AuthSession.token`
  /// zurückgibt. Solange er null liefert, geht kein Authorization-Header
  /// raus. AuthProvider verdrahtet ihn in seinem init().
  String? Function()? tokenProvider;

  String get baseUrl => _kServerBaseUrl;

  /// J5 (Plan v2): no-op. ApiService hält keinen in-memory State mehr
  /// (Token kommt via tokenProvider). Bleibt als idempotenter Hook für
  /// AuthProvider.init() + bestehende Aufrufer.
  Future<void> init() async {}

  String? get _token => tokenProvider?.call();
  bool get hasToken => (_token ?? '').isNotEmpty;

  // ── Token-Persistenz (Storage als reines Detail, nicht Truth) ──────────────

  /// Liest den persistierten Token beim App-Boot. AuthProvider nutzt das,
  /// um die Session zu rehydrieren. Returns null wenn keiner gespeichert.
  Future<String?> readPersistedToken() async {
    try {
      return await _storage.read(key: _tokenKey);
    } catch (_) {
      return null;
    }
  }

  /// Persistiert den Token (nach Login/Signup). Setzt KEINE in-memory
  /// Quelle — die lebt in der AuthSession des AuthProviders.
  Future<void> persistToken(String token) async {
    await _storage.write(key: _tokenKey, value: token);
  }

  Future<Map<String, dynamic>?> readRememberedProfile(String token) async {
    try {
      final raw = await _storage.read(key: _profileKey);
      if (raw == null) return null;
      final profile = jsonDecode(raw) as Map<String, dynamic>;
      if (profile.remove('token') != token) return null;
      return profile;
    } catch (_) {
      return null;
    }
  }

  Future<void> rememberProfile(AuthSession session) async {
    try {
      await _storage.write(key: _profileKey, value: jsonEncode({
        'token': session.token,
        'id': session.id,
        'email': session.email,
        'pending_deletion_at': session.pendingDeletionAt,
      }));
    } catch (_) {}
  }

  /// Löscht den persistierten Token (Logout).
  Future<void> clearPersistedToken() async {
    try {
      await _storage.delete(key: _tokenKey);
      await _storage.delete(key: _profileKey);
    } catch (_) {}
  }

  Future<Map<String, dynamic>?> getReminderSettings() => _get('/reminders/settings');

  Future<bool> setReminderEmail(bool enabled) async =>
      await _put('/reminders/settings', {'email_enabled': enabled}) != null;

  Future<bool> testReminderEmail() async =>
      (await _post('/reminders/test-email', const {}))?['sent'] == true;

  // ── Auth ──────────────────────────────────────────────────────────────────

  /// Returns `(user, token, errorMessage)`: on success `user` + `token`
  /// are set; on failure both null and `error` carries a hint. J5: der
  /// Token wird persistiert UND zurückgegeben — die Session baut der
  /// AuthProvider daraus (eine Quelle).
  Future<({Map<String, dynamic>? user, String? token, String? error})> login(
      String email, String password) async {
    try {
      final response = await http
          .post(
            Uri.parse('$baseUrl/auth/login'),
            headers: const {'Content-Type': 'application/json'},
            body: jsonEncode({'email': email, 'password': password}),
          )
          .timeout(const Duration(seconds: 15));
      if (response.statusCode == 200) {
        final body = jsonDecode(response.body) as Map<String, dynamic>;
        final token = body['token'] as String;
        await persistToken(token);
        return (
          user: body['user'] as Map<String, dynamic>,
          token: token,
          error: null,
        );
      }
      if (response.statusCode == 401) {
        return (user: null, token: null, error: 'E-Mail oder Passwort falsch.');
      }
      return (
        user: null,
        token: null,
        error: 'Anmeldung fehlgeschlagen (HTTP ${response.statusCode}).',
      );
    } catch (e) {
      return (user: null, token: null, error: 'Server nicht erreichbar.');
    }
  }

  /// Plan 4.3: Signup mit Einladungs-Code. Returns (user, token, error).
  /// J5: Token persistiert + zurückgegeben, Session baut der AuthProvider.
  Future<({Map<String, dynamic>? user, String? token, String? error})> signup({
    required String email,
    required String password,
    required String inviteCode,
  }) async {
    try {
      final response = await http
          .post(
            Uri.parse('$baseUrl/auth/signup'),
            headers: const {'Content-Type': 'application/json'},
            body: jsonEncode({
              'email': email,
              'password': password,
              'invite_code': inviteCode,
            }),
          )
          .timeout(const Duration(seconds: 15));
      if (response.statusCode == 200) {
        final body = jsonDecode(response.body) as Map<String, dynamic>;
        final token = body['token'] as String;
        await persistToken(token);
        return (
          user: body['user'] as Map<String, dynamic>,
          token: token,
          error: null,
        );
      }
      try {
        final body = jsonDecode(response.body) as Map<String, dynamic>;
        return (
          user: null,
          token: null,
          error: body['detail']?.toString() ??
              'Registrierung fehlgeschlagen (HTTP ${response.statusCode}).',
        );
      } catch (_) {
        return (
          user: null,
          token: null,
          error: 'Registrierung fehlgeschlagen (HTTP ${response.statusCode}).',
        );
      }
    } catch (_) {
      return (user: null, token: null, error: 'Server nicht erreichbar.');
    }
  }

  /// Plan 4.3: Neue Einladung erzeugen. Returns (code, error).
  Future<({String? code, String? error})> createInvite() async {
    try {
      final response = await http
          .post(
            Uri.parse('$baseUrl/auth/invite'),
            headers: {
              'Content-Type': 'application/json',
              if (_token != null) 'Authorization': 'Bearer $_token',
            },
          )
          .timeout(const Duration(seconds: 15));
      if (response.statusCode == 200) {
        final body = jsonDecode(response.body) as Map<String, dynamic>;
        return (code: body['code']?.toString(), error: null);
      }
      try {
        final body = jsonDecode(response.body) as Map<String, dynamic>;
        return (
          code: null,
          error: body['detail']?.toString() ?? 'Fehler ${response.statusCode}.',
        );
      } catch (_) {
        return (code: null, error: 'Fehler ${response.statusCode}.');
      }
    } catch (_) {
      return (code: null, error: 'Server nicht erreichbar.');
    }
  }

  /// Liste aller Einladungs-Codes des Aufrufers (offen + eingelöst +
  /// abgelaufen, sortiert offen zuerst). Null bei transport failure.
  Future<List<Map<String, dynamic>>?> listInvites() async {
    final body = await _get('/auth/invites');
    if (body == null) return null;
    return List<Map<String, dynamic>>.from(body['codes'] as List? ?? const []);
  }

  // ── Web Push (Notifications Phase 1) ───────────────────────────────────────

  /// Holt den öffentlichen VAPID-Key fürs Client-applicationServerKey.
  /// Null wenn Push server-seitig nicht konfiguriert ist (503) oder offline.
  Future<String?> getVapidPublicKey() async {
    final body = await _get('/push/vapid-public-key');
    return body?['public_key'] as String?;
  }

  /// Speichert eine Browser-Push-Subscription server-seitig.
  Future<bool> subscribePush(String endpoint, Map<String, dynamic> keys) async {
    final body = await _post('/push/subscribe', {
      'endpoint': endpoint,
      'keys': keys,
    });
    return body?['ok'] == true;
  }

  /// Entfernt eine Subscription server-seitig.
  Future<bool> unsubscribePush(String endpoint) async {
    final body = await _post('/push/unsubscribe', {'endpoint': endpoint});
    return body?['ok'] == true;
  }

  /// Löst einen Test-Push an alle eigenen Geräte aus. Returns Anzahl
  /// gesendeter Pushes (0 = keine Subscription / nicht konfiguriert).
  Future<int> testPush() async {
    final body = await _post('/push/test', const {});
    return (body?['sent'] as int?) ?? 0;
  }

  /// Plan 4.1: Passwort ändern. Returns null bei Erfolg, oder einen
  /// Fehlerstring (Server-Detail: „Aktuelles Passwort falsch.",
  /// „Neues Passwort braucht mindestens 8 Zeichen.", etc.).
  /// Transport-Fehler → generischer Fallback-Text.
  Future<String?> changePassword({
    required String currentPassword,
    required String newPassword,
  }) async {
    final url = Uri.parse('$baseUrl/auth/password');
    try {
      final response = await http
          .post(
            url,
            headers: {
              'Content-Type': 'application/json',
              if (_token != null) 'Authorization': 'Bearer $_token',
            },
            body: jsonEncode({
              'current_password': currentPassword,
              'new_password': newPassword,
            }),
          )
          .timeout(const Duration(seconds: 15));
      if (response.statusCode == 200) return null;
      try {
        final body = jsonDecode(response.body) as Map<String, dynamic>;
        return body['detail']?.toString() ?? 'Fehler ${response.statusCode}.';
      } catch (_) {
        return 'Fehler ${response.statusCode}.';
      }
    } catch (_) {
      return 'Server nicht erreichbar.';
    }
  }

  /// Plan 4.2: Account-Soft-Delete starten. Setzt pending_deletion_at
  /// server-seitig auf now + 30d. Returns (ok, error?, deletionAt?).
  /// Re-Auth via aktuelles Passwort obligatorisch.
  Future<({bool ok, String? error, String? deletionAt})> requestDeletion(
      String currentPassword) async {
    final url = Uri.parse('$baseUrl/auth/request-deletion');
    try {
      final response = await http
          .post(
            url,
            headers: {
              'Content-Type': 'application/json',
              if (_token != null) 'Authorization': 'Bearer $_token',
            },
            body: jsonEncode({'current_password': currentPassword}),
          )
          .timeout(const Duration(seconds: 15));
      if (response.statusCode == 200) {
        final body = jsonDecode(response.body) as Map<String, dynamic>;
        return (
          ok: true,
          error: null,
          deletionAt: body['pending_deletion_at']?.toString(),
        );
      }
      try {
        final body = jsonDecode(response.body) as Map<String, dynamic>;
        return (
          ok: false,
          error: body['detail']?.toString() ?? 'Fehler ${response.statusCode}.',
          deletionAt: null,
        );
      } catch (_) {
        return (ok: false, error: 'Fehler ${response.statusCode}.', deletionAt: null);
      }
    } catch (_) {
      return (ok: false, error: 'Server nicht erreichbar.', deletionAt: null);
    }
  }

  /// Plan 4.2: laufende Soft-Deletion abbrechen. Aufgerufen vom roten
  /// Dashboard-Banner. Returns true bei Erfolg.
  Future<bool> cancelDeletion() async {
    final body = await _post('/auth/cancel-deletion', const {});
    return body?['ok'] == true;
  }

  /// Returns the current user from the server. `null` on any failure
  /// (incl. 401 — caller should treat that as "log out").
  Future<Map<String, dynamic>?> getMe() async {
    final body = await _get('/auth/me', timeout: const Duration(seconds: 4));
    return body?['user'] as Map<String, dynamic>?;
  }

  // ── Capture ───────────────────────────────────────────────────────────────

  /// Returns null on failure (offline / server down).
  Future<CaptureResult?> capture(
    String text, {
    String? noteId,
    String? remindAt,
  }) async {
    // tz-Offset mitschicken, damit Scribe „heute Abend" lokal auflöst
    // und der Server korrekt nach UTC konvertiert.
    final body = await _post('/capture', {
      'text': text,
      if (noteId != null) 'note_id': noteId,
      if (remindAt != null) 'remind_at': remindAt,
      'tz_offset_minutes': DateTime.now().timeZoneOffset.inMinutes,
    });
    if (body == null) return null;
    final hallStr = (body['hall'] as String? ?? 'unclassified').toLowerCase();
    final hall = switch (hallStr) {
      'fact' => MemoryHall.fact,
      'event' => MemoryHall.event,
      'discovery' => MemoryHall.discovery,
      'preference' => MemoryHall.preference,
      'advice' => MemoryHall.advice,
      _ => MemoryHall.unclassified,
    };
    // Plan 2.1: similar_notes vom Server in typed CaptureSimilar überführen.
    // Server liefert nur Treffer ≥ 0.75 cosine; Client filtert hier nicht
    // noch mal nach — Schwelle gehört server-seitig zentralisiert.
    final rawSimilar = body['similar_notes'] as List? ?? const [];
    final similarNotes = rawSimilar
        .cast<Map<String, dynamic>>()
        .map((m) => CaptureSimilar(
              noteId: m['note_id'] as String,
              title: m['title'] as String,
              similarity: (m['similarity'] as num).toDouble(),
            ))
        .toList(growable: false);
    return CaptureResult(
      noteId: body['note_id'] as String,
      title: body['title'] as String,
      tags: List<String>.from(body['tags'] as List),
      filePath: body['file_path'] as String,
      para: (body['folder'] ?? body['para']) as String,
      hall: hall,
      suggestedWing: (body['collection'] ?? body['suggested_wing']) as String?,
      thoughtType: thoughtTypeFromServer(
        (body['note_type'] ?? body['thought_type']) as String?,
      ),
      remindAt: body['remind_at'] as String?,
      similarNotes: similarNotes,
    );
  }

  // ── Search ─────────────────────────────────────────────────────────────────

  Future<List<Map<String, dynamic>>?> search(
    String query, {
    String? folder,
    String? wing,
    String? hall,
  }) async {
    var url = '/search?q=${Uri.encodeComponent(query)}';
    if (folder != null) url += '&folder=${Uri.encodeComponent(folder)}';
    if (wing != null) url += '&collection=${Uri.encodeComponent(wing)}';
    if (hall != null) url += '&hall=${Uri.encodeComponent(hall)}';
    final body = await _get(url);
    if (body == null) return null;
    return List<Map<String, dynamic>>.from(body['results'] as List);
  }

  // ── Inbox ──────────────────────────────────────────────────────────────────

  Future<List<Map<String, dynamic>>?> getInbox() async {
    final body = await _get('/inbox');
    if (body == null) return null;
    return List<Map<String, dynamic>>.from(body['notes'] as List);
  }

  Future<bool> triageAll() async {
    final body = await _post('/inbox/triage', {});
    return body != null;
  }

  // ── Vault Status ───────────────────────────────────────────────────────────

  Future<Map<String, dynamic>?> getVaultStatus() async {
    return _get('/vault/status');
  }

  // ── Vault Notes (full sync) ────────────────────────────────────────────────

  Future<List<Map<String, dynamic>>?> getVaultNotes({int limit = 2000}) async {
    final body = await _get('/vault/notes?limit=$limit');
    if (body == null) return null;
    return List<Map<String, dynamic>>.from(body['notes'] as List);
  }

  /// Update an existing note on the server. Returns the new file path on
  /// success, null on failure (offline, not-found, validation error).
  /// Caller should treat null as "queue for retry".
  Future<String?> updateNote({
    required String filePath,
    String? title,
    String? content,
    List<String>? tags,
    String? status,
    String? folder,
    String? para,
    String? hall,
    String? collection,
    String? wing,
    String? noteType,
    String? thoughtType,
    String? remindAt,
  }) async {
    final body = await _put('/vault/notes', {
      'file_path': filePath,
      if (title != null) 'title': title,
      if (content != null) 'content': content,
      if (tags != null) 'tags': tags,
      if (status != null) 'status': status,
      if (folder != null) 'folder': folder,
      if (para != null) 'para': para,
      if (hall != null) 'hall': hall,
      if (collection != null) 'collection': collection,
      if (wing != null) 'wing': wing,
      if (noteType != null) 'note_type': noteType,
      if (thoughtType != null) 'thought_type': thoughtType,
      if (remindAt != null) 'remind_at': remindAt,
    });
    if (body == null) return null;
    return body['file_path'] as String?;
  }

  /// Delete a note on the server. Returns true on success.
  Future<bool> deleteVaultNote(String filePath) async {
    final body = await _delete('/vault/notes', {'file_path': filePath});
    return body != null;
  }

  // ── Resurfacing (Wave 3) ──────────────────────────────────────────────────

  /// Liefert bis zu [limit] Notiz-IDs für „taucht wieder auf". Server
  /// markiert sie sofort als gezeigt — wir senden also keinen separaten
  /// „shown"-Call. Null = transport failure (Client kann lokalen Fallback
  /// zeigen); leere Liste = wirklich nichts da.
  Future<List<String>?> getResurfacingToday({int limit = 3}) async {
    final body = await _get('/resurfacing/today?limit=$limit');
    if (body == null) return null;
    final list = body['notes'] as List?;
    if (list == null) return const [];
    return list
        .cast<Map<String, dynamic>>()
        .map((n) => n['id']?.toString())
        .whereType<String>()
        .toList(growable: false);
  }

  /// Resurfacing-Karte wurde geöffnet → 30-Tage-Pause server-seitig.
  /// Fire-and-forget aus Sicht des Clients — Fehler verschluckt, weil
  /// Tracking nie den Open-Flow blockieren darf.
  Future<void> markResurfacingEngaged(String noteId) async {
    await _post('/resurfacing/${Uri.encodeComponent(noteId)}/engaged', const {});
  }

  // ── Related Notes (embedding-based) ───────────────────────────────────────

  /// Returns up to [limit] notes most similar to [noteId] per the embedding
  /// index. Returns null on transport failure, `[]` if the index is disabled
  /// or the note isn't indexed yet.
  Future<List<Map<String, dynamic>>?> getRelated(String noteId,
      {int limit = 5}) async {
    final body = await _get(
      '/vault/related/${Uri.encodeComponent(noteId)}?limit=$limit',
    );
    if (body == null) return null;
    final list = body['related'] as List?;
    return list?.cast<Map<String, dynamic>>() ?? const [];
  }

  // ── Wings ─────────────────────────────────────────────────────────────────

  Future<List<Map<String, dynamic>>?> getWings() async {
    final body = await _get('/vault/wings');
    if (body == null) return null;
    final list = body['wings'] as List?;
    return list?.cast<Map<String, dynamic>>();
  }

  Future<int?> renameWing(String oldWing, String newWing) async {
    final body = await _put('/vault/wings/rename', {
      'old_wing': oldWing,
      'new_wing': newWing,
    });
    if (body == null) return null;
    return body['updated'] as int?;
  }

  // ── Identity ──────────────────────────────────────────────────────────────

  Future<String?> getIdentity() async {
    final body = await _get('/vault/identity');
    return body?['content'] as String?;
  }

  Future<bool> updateIdentity(String content) async {
    final body = await _put('/vault/identity', {'content': content});
    return body != null;
  }

  // ── Agents ────────────────────────────────────────────────────────────────

  /// Invoke an agent by name (scribe, seeker, sorter, librarian, connector).
  /// Returns the full response dict: {agent, content, metadata}.
  Future<Map<String, dynamic>?> invokeAgent(
    String name,
    String message, {
    Map<String, dynamic>? context,
  }) async {
    return _post('/agent/$name', {
      'message': message,
      if (context != null) 'context': context,
    });
  }

  // ── Hybrid-BYOM AI Settings ───────────────────────────────────────────────

  Future<Map<String, dynamic>?> getAISettings() async {
    return _get('/settings/ai');
  }

  Future<Map<String, dynamic>?> updateAISettings(
    Map<String, String?> updates,
  ) async {
    return _put('/settings/ai', updates);
  }

  Future<Map<String, dynamic>?> testAISettings() async {
    return _post('/settings/ai/test', const {});
  }

  // ── Discovery ─────────────────────────────────────────────────────────────

  /// Fetch daily discovery insight (connection between recent notes).
  /// Cached 24h on the server. Returns null on failure.
  Future<Map<String, dynamic>?> getDiscovery() async {
    return _get('/discovery/daily');
  }

  /// Pause the (note_a, note_b) pair for 14 days on the server so the
  /// daily-discovery card stops suggesting it.
  Future<bool> dismissConnection(String noteAId, String noteBId) async {
    final body = await _post('/discovery/dismiss', {
      'note_a_id': noteAId,
      'note_b_id': noteBId,
    });
    return body != null;
  }

  // ── Health Check ───────────────────────────────────────────────────────────

  Future<bool> ping() async {
    try {
      final response = await http
          .get(Uri.parse('$baseUrl/health'))
          .timeout(const Duration(seconds: 5));
      return response.statusCode == 200;
    } catch (_) {
      return false;
    }
  }

  /// Verbose health check used by the Settings "Test Connection" button.
  /// Returns latency in ms when reachable, or a short error message.
  Future<({bool ok, int? latencyMs, String? error})>
      pingWithLatency() async {
    final sw = Stopwatch()..start();
    try {
      final response = await http
          .get(Uri.parse('$baseUrl/health'))
          .timeout(const Duration(seconds: 5));
      sw.stop();
      if (response.statusCode == 200) {
        return (ok: true, latencyMs: sw.elapsedMilliseconds, error: null);
      }
      return (
        ok: false,
        latencyMs: sw.elapsedMilliseconds,
        error: 'HTTP ${response.statusCode}',
      );
    } catch (e) {
      sw.stop();
      return (ok: false, latencyMs: null, error: e.toString());
    }
  }

  // ── Internal ───────────────────────────────────────────────────────────────

  Map<String, String> get _headers => {
        'Content-Type': 'application/json',
        if (_token != null) 'Authorization': 'Bearer $_token',
      };

  /// Centralized 401-handling: fires the AuthProvider's logout once.
  void _handle401(int statusCode) {
    if (statusCode == 401) {
      try {
        onUnauthorized?.call();
      } catch (_) {}
    }
  }

  Future<Map<String, dynamic>?> _get(
    String path, {
    Duration timeout = const Duration(seconds: 15),
  }) async {
    final token = _token;
    if (token == null || token.isEmpty) return null;
    try {
      final response = await http
          .get(Uri.parse('$baseUrl$path'), headers: _headers)
          .timeout(timeout);
      if (response.statusCode == 200) {
        return jsonDecode(response.body) as Map<String, dynamic>;
      }
      if (_token == token) _handle401(response.statusCode);
      debugPrint('ApiService GET $path → ${response.statusCode}');
      return null;
    } catch (e) {
      debugPrint('ApiService GET $path error: $e');
      return null;
    }
  }

  Future<Map<String, dynamic>?> _put(String path, Map<String, dynamic> body) async {
    final token = _token;
    if (token == null || token.isEmpty) return null;
    try {
      final response = await http
          .put(
            Uri.parse('$baseUrl$path'),
            headers: _headers,
            body: jsonEncode(body),
          )
          .timeout(const Duration(seconds: 30));
      if (response.statusCode == 200) {
        return jsonDecode(response.body) as Map<String, dynamic>;
      }
      if (_token == token) _handle401(response.statusCode);
      debugPrint('ApiService PUT $path → ${response.statusCode}');
      return null;
    } catch (e) {
      debugPrint('ApiService PUT $path error: $e');
      return null;
    }
  }

  Future<Map<String, dynamic>?> _delete(String path, Map<String, dynamic> body) async {
    final token = _token;
    if (token == null || token.isEmpty) return null;
    try {
      final request = http.Request('DELETE', Uri.parse('$baseUrl$path'))
        ..headers.addAll(_headers)
        ..body = jsonEncode(body);
      final streamed = await request.send().timeout(const Duration(seconds: 15));
      final response = await http.Response.fromStream(streamed);
      if (response.statusCode == 200) {
        return jsonDecode(response.body) as Map<String, dynamic>;
      }
      if (_token == token) _handle401(response.statusCode);
      debugPrint('ApiService DELETE $path → ${response.statusCode}');
      return null;
    } catch (e) {
      debugPrint('ApiService DELETE $path error: $e');
      return null;
    }
  }

  Future<Map<String, dynamic>?> _post(String path, Map<String, dynamic> body) async {
    final token = _token;
    if (token == null || token.isEmpty) return null;
    try {
      final response = await http
          .post(
            Uri.parse('$baseUrl$path'),
            headers: _headers,
            body: jsonEncode(body),
          )
          .timeout(const Duration(seconds: 30));
      if (response.statusCode == 200) {
        return jsonDecode(response.body) as Map<String, dynamic>;
      }
      if (_token == token) _handle401(response.statusCode);
      debugPrint('ApiService POST $path → ${response.statusCode}');
      return null;
    } catch (e) {
      debugPrint('ApiService POST $path error: $e');
      return null;
    }
  }
}

class CaptureResult {
  final String noteId;
  final String title;
  final List<String> tags;
  final String filePath;
  final String para;
  final MemoryHall hall;
  final String? suggestedWing;
  final ThoughtType thoughtType;
  /// Plan 2.1: Nachbarn der gerade gespeicherten Notiz (≥ 0.75 cosine,
  /// max 3). Leer wenn Embedding-Index aus oder nichts über Schwelle.
  final List<CaptureSimilar> similarNotes;
  final String? remindAt;

  const CaptureResult({
    required this.noteId,
    required this.title,
    required this.tags,
    required this.filePath,
    required this.para,
    this.hall = MemoryHall.unclassified,
    this.suggestedWing,
    this.thoughtType = ThoughtType.standard,
    this.similarNotes = const [],
    this.remindAt,
  });
}

/// Ein semantischer Nachbar der gerade gespeicherten Notiz, vom Server
/// im Capture-Response geliefert. Eigene Klasse statt Map, weil das
/// Tuple {note_id, title, similarity} an mehreren Stellen weiterwandert
/// (Provider, Bottom-Sheet, Navigation).
class CaptureSimilar {
  final String noteId;
  final String title;
  final double similarity;

  const CaptureSimilar({
    required this.noteId,
    required this.title,
    required this.similarity,
  });
}
