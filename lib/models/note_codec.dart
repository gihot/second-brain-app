/// Single source of truth for translating between [Note] objects and the
/// JSON/Markdown representations used by the server, the vault export
/// pipeline, and any imported markdown files.
///
/// Everything that converts an enum to a server string (`'01-Projects'`,
/// `'inbox'`, `'preference'`, …) — or back — lives here. No state, just
/// pure functions. Add a new enum value? You only edit this file.
library;

import 'note_model.dart';

// ── Enum ↔ server-canonical string ───────────────────────────────────────

String statusToServer(NoteStatus s) => switch (s) {
      NoteStatus.inbox => 'inbox',
      NoteStatus.processed => 'processed',
      NoteStatus.archived => 'archived',
    };

NoteStatus statusFromServer(String? raw) {
  final s = raw?.trim().toLowerCase() ?? '';
  return switch (s) {
    'processed' => NoteStatus.processed,
    'archived' => NoteStatus.archived,
    _ => NoteStatus.inbox,
  };
}

String paraToServer(ParaCategory p) => switch (p) {
      ParaCategory.inbox => '00-Inbox',
      ParaCategory.projects => '01-Projects',
      ParaCategory.areas => '02-Areas',
      ParaCategory.resources => '03-Resources',
      ParaCategory.friends => 'friends',
      ParaCategory.archive => '04-Archive',
    };

/// v2 human-friendly folder key sent to NoteStore.
String folderToServer(ParaCategory p) => switch (p) {
      ParaCategory.inbox => 'inbox',
      ParaCategory.projects => 'projects',
      ParaCategory.areas => 'life',
      ParaCategory.resources => 'knowledge',
      ParaCategory.friends => 'friends',
      ParaCategory.archive => 'archive',
    };

/// Human-friendly German label for the folder/area axis.
String folderLabel(ParaCategory p) => switch (p) {
      ParaCategory.inbox => 'Eingang',
      ParaCategory.projects => 'Projekte',
      ParaCategory.areas => 'Alltag',
      ParaCategory.resources => 'Wissen',
      ParaCategory.friends => 'Freunde',
      ParaCategory.archive => 'Archiv',
    };

ParaCategory paraFromServer(String? raw) {
  final s = raw?.trim().toLowerCase() ?? '';
  // Tolerate v2 folder keys AND legacy v1 PARA folder names.
  return switch (s) {
    '01-projects' || 'projects' || 'projekte' => ParaCategory.projects,
    '02-areas' || 'areas' || 'life' || 'alltag' => ParaCategory.areas,
    '03-resources' || 'resources' || 'knowledge' || 'wissen' =>
      ParaCategory.resources,
    'friends' || 'freunde' => ParaCategory.friends,
    '04-archive' || 'archive' || 'archiv' => ParaCategory.archive,
    _ => ParaCategory.inbox,
  };
}

String hallToServer(MemoryHall h) => switch (h) {
      MemoryHall.fact => 'fact',
      MemoryHall.event => 'event',
      MemoryHall.discovery => 'discovery',
      MemoryHall.preference => 'preference',
      MemoryHall.advice => 'advice',
      MemoryHall.unclassified => 'unclassified',
    };

MemoryHall hallFromServer(String? raw) {
  final s = raw?.trim().toLowerCase() ?? '';
  return switch (s) {
    'fact' => MemoryHall.fact,
    'event' => MemoryHall.event,
    'discovery' => MemoryHall.discovery,
    'preference' => MemoryHall.preference,
    'advice' => MemoryHall.advice,
    _ => MemoryHall.unclassified,
  };
}

String thoughtTypeToServer(ThoughtType t) => switch (t) {
      ThoughtType.standard => 'standard',
      ThoughtType.reminder => 'reminder',
      ThoughtType.question => 'question',
      ThoughtType.idea => 'idea',
      ThoughtType.person => 'person',
    };

/// v2 human-friendly note_type key sent to NoteStore.
String noteTypeToServer(ThoughtType t) => switch (t) {
      ThoughtType.standard => 'note',
      ThoughtType.reminder => 'reminder',
      ThoughtType.question => 'question',
      ThoughtType.idea => 'idea',
      ThoughtType.person => 'person',
    };

/// Human-friendly German label for the note type axis.
String noteTypeLabel(ThoughtType t) => switch (t) {
      ThoughtType.standard => 'Notiz',
      ThoughtType.reminder => 'Termin',
      ThoughtType.question => 'Frage',
      ThoughtType.idea => 'Idee',
      ThoughtType.person => 'Leute & Fakten',
    };

ThoughtType thoughtTypeFromServer(String? raw) {
  final s = raw?.trim().toLowerCase() ?? '';
  return switch (s) {
    'reminder' || 'termin' => ThoughtType.reminder,
    'question' || 'frage' => ThoughtType.question,
    'idea' || 'idee' => ThoughtType.idea,
    'person' || 'leute' => ThoughtType.person,
    _ => ThoughtType.standard,
  };
}

// ── Map ↔ Note ───────────────────────────────────────────────────────────

/// Builds a [Note] from a frontmatter/server map. Returns `null` for any
/// payload that's missing the bare essentials (id + title).
///
/// Tolerates the server's stringified tag list (`'["a", "b"]'`) as well as
/// a real `List<String>` (from the YAML importer).
Note? noteFromMap(Map<String, dynamic> m) {
  final id = (m['id'] as String?)?.trim();
  final title = (m['title'] as String?)?.trim();
  if (id == null || id.isEmpty || title == null || title.isEmpty) {
    return null;
  }

  final tags = _parseTagsField(m['tags']);
  final created = _parseDate(m['created']) ?? DateTime.now();
  final modified = _parseDate(m['modified']) ?? created;

  final wing = ((m['collection'] ?? m['wing']) as String?)?.trim();
  final remindAt = (m['remind_at'] as String?)?.trim();

  return Note(
    id: id,
    title: title,
    content: (m['content'] as String?) ?? '',
    tags: tags,
    created: created,
    modified: modified,
    status: statusFromServer(m['status'] as String?),
    para: paraFromServer((m['folder'] ?? m['para']) as String?),
    filePath: m['file_path'] as String?,
    hall: hallFromServer(m['hall'] as String?),
    wing: (wing == null || wing.isEmpty) ? null : wing,
    thoughtType: thoughtTypeFromServer((m['note_type'] ?? m['thought_type']) as String?),
    remindAt: (remindAt == null || remindAt.isEmpty) ? null : remindAt,
  );
}

/// Serializes a [Note] into the map shape the `PUT /vault/notes` endpoint
/// (and the local pending-write queue) expects.
Map<String, dynamic> noteToServerMap(Note n) => {
      'op': 'update',
      'note_id': n.id,
      'file_path': n.filePath,
      'title': n.title,
      'content': _stripFrontmatter(n.content),
      'tags': n.tags,
      'status': statusToServer(n.status),
      'folder': folderToServer(n.para),
      'para': paraToServer(n.para),
      'hall': hallToServer(n.hall),
      if (n.wing != null) 'wing': n.wing,
      if (n.wing != null) 'collection': n.wing,
      'note_type': noteTypeToServer(n.thoughtType),
      'thought_type': thoughtTypeToServer(n.thoughtType),
      if (n.remindAt != null) 'remind_at': n.remindAt,
    };

// ── Internal helpers ─────────────────────────────────────────────────────

List<String> _parseTagsField(dynamic raw) {
  if (raw == null) return const [];
  if (raw is List) {
    return raw.map((e) => e.toString().trim()).where((t) => t.isNotEmpty).toList();
  }
  final s = raw.toString().trim();
  if (s.isEmpty) return const [];
  // Inline list form: ["a", "b"] or [a, b]
  if (s.startsWith('[') && s.endsWith(']')) {
    final inner = s.substring(1, s.length - 1);
    return inner
        .split(',')
        .map((t) => t.trim().replaceAll(RegExp("^[\"']|[\"']\$"), ''))
        .where((t) => t.isNotEmpty)
        .toList();
  }
  return [s];
}

DateTime? _parseDate(dynamic raw) {
  if (raw == null) return null;
  return DateTime.tryParse(raw.toString().trim());
}

String _stripFrontmatter(String content) {
  final match = RegExp(r'^---.*?---\s*', dotAll: true).firstMatch(content);
  if (match == null) return content;
  return content.substring(match.end);
}
