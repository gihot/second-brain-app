import 'dart:convert';
import 'dart:typed_data';

import 'package:archive/archive.dart';
import 'package:flutter/foundation.dart';

import '../models/note_codec.dart';
import '../models/note_model.dart';
import 'cache_service.dart';
import 'vault_export_download.dart';
import 'vault_import_service.dart';

/// Bundles all local notes into a ZIP and (on web) triggers a browser
/// download. Symmetric counterpart of [VaultImportService] — the same
/// frontmatter format is used so a ZIP exported here can be re-imported
/// later, or extracted and committed to the GitHub vault manually.
class VaultExportService {
  VaultExportService._();
  static final instance = VaultExportService._();

  static const String _lastBackupKey = 'last_backup_at';

  /// Returns the file name that was offered for download.
  Future<String> exportZip() async {
    final notes = CacheService.instance.getAllNotes();
    final archive = Archive();

    final seenPaths = <String>{};
    for (final n in notes) {
      final md = _toMarkdown(n);
      final bytes = utf8.encode(md);
      // Mirror the vault folder layout the server uses, deduplicating
      // identical titles inside the same PARA folder.
      final folder = paraToServer(n.para);
      final baseName = _safeFilename(n.title.isEmpty ? n.id : n.title);
      var archivePath = '$folder/$baseName.md';
      if (!seenPaths.add(archivePath)) {
        final suffix = n.id.length > 8 ? n.id.substring(0, 8) : n.id;
        archivePath = '$folder/$baseName-$suffix.md';
        seenPaths.add(archivePath);
      }
      archive.addFile(
        ArchiveFile(archivePath, bytes.length, bytes),
      );
    }

    // Manifest for traceability + future migration tools.
    final manifest = {
      'exportedAt': DateTime.now().toIso8601String(),
      'noteCount': notes.length,
      'schemaVersion': 1,
    };
    final manifestBytes = utf8.encode(jsonEncode(manifest));
    archive.addFile(
      ArchiveFile('manifest.json', manifestBytes.length, manifestBytes),
    );

    final zipBytes = ZipEncoder().encode(archive);
    final ts = DateTime.now();
    final stamp =
        '${ts.year}${_pad(ts.month)}${_pad(ts.day)}-${_pad(ts.hour)}${_pad(ts.minute)}';
    final fileName = 'brain-vault-$stamp.zip';

    await triggerZipDownload(Uint8List.fromList(zipBytes), fileName);

    await _stampLastBackup();
    return fileName;
  }

  /// Imports a ZIP previously exported (or any zip containing matching
  /// `.md` files with our frontmatter). Returns the same report shape as
  /// [VaultImportService.importFiles].
  Future<ImportReport> importZip(Uint8List zipBytes) async {
    final archive = ZipDecoder().decodeBytes(zipBytes);
    final files = <({String filename, Uint8List bytes})>[];
    for (final f in archive.files) {
      if (!f.isFile) continue;
      if (!f.name.toLowerCase().endsWith('.md')) continue;
      final raw = f.content as List<int>;
      files.add((filename: f.name, bytes: Uint8List.fromList(raw)));
    }
    return VaultImportService.instance.importFiles(files);
  }

  // ── Backup-Reminder helpers ─────────────────────────────────────────────

  DateTime? get lastBackupAt {
    final iso = CacheService.instance.getString(_lastBackupKey);
    if (iso == null) return null;
    return DateTime.tryParse(iso);
  }

  int? get daysSinceLastBackup {
    final last = lastBackupAt;
    if (last == null) return null;
    return DateTime.now().difference(last).inDays;
  }

  Future<void> _stampLastBackup() =>
      CacheService.instance.setString(_lastBackupKey, DateTime.now().toIso8601String());

  // ── Format helpers (mirror server/services/vault_service.py) ────────────

  String _toMarkdown(Note n) {
    final buf = StringBuffer();
    buf.writeln('---');
    buf.writeln('id: ${n.id}');
    buf.writeln('title: ${n.title}');
    buf.writeln('tags: ${jsonEncode(n.tags)}');
    buf.writeln('created: ${n.created.toIso8601String()}');
    buf.writeln('modified: ${n.modified.toIso8601String()}');
    buf.writeln('status: ${statusToServer(n.status)}');
    buf.writeln('para: ${paraToServer(n.para)}');
    buf.writeln('hall: ${hallToServer(n.hall)}');
    if (n.wing != null && n.wing!.isNotEmpty) {
      buf.writeln('wing: ${n.wing}');
    }
    buf.writeln('thought_type: ${thoughtTypeToServer(n.thoughtType)}');
    if (n.remindAt != null && n.remindAt!.isNotEmpty) {
      buf.writeln('remind_at: ${n.remindAt}');
    }
    buf.writeln('---');
    buf.writeln();
    buf.write(_stripExistingFrontmatter(n.content));
    return buf.toString();
  }

  String _stripExistingFrontmatter(String content) {
    final match = RegExp(r'^---.*?---\s*', dotAll: true).firstMatch(content);
    if (match == null) return content;
    return content.substring(match.end);
  }

  String _safeFilename(String s) {
    // Drop characters Windows / iOS would choke on.
    final cleaned = s.replaceAll(RegExp(r'[<>:"/\\|?*\x00-\x1f]'), '').trim();
    if (cleaned.isEmpty) return 'note';
    return cleaned.length > 80 ? cleaned.substring(0, 80) : cleaned;
  }

  String _pad(int n) => n.toString().padLeft(2, '0');
}
