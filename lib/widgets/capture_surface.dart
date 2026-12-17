import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../providers/capture_provider.dart';
import '../screens/note_detail_screen.dart';
import '../services/api_service.dart' show CaptureSimilar;
import '../services/speech_service.dart';
import '../theme/brain_colors.dart';
import '../theme/brain_spacing.dart';
import '../theme/brain_typography.dart';

/// Macro-state of the capture surface. One field replaces what used to
/// be four orthogonal-ish bools (_holdRecording, _pendingHoldCapture,
/// _saving, _justSaved). Focus and reminder-toggle remain separate
/// because they're independent concerns (the field can be focused while
/// recording or while saving — they're not macro modes).
///
/// Transitions (happy paths):
///   idle  → recording      (tap mic)
///   idle  → holdRecording  (long-press mic)
///   recording → idle       (tap mic again / speech.onEnd)
///   holdRecording → holdSettling   (release mic)
///   holdSettling → saving           (got text → auto-submit)
///   holdSettling → idle             (no text → back to rest)
///   idle  → saving         (tap "Erfassen")
///   saving → justSaved → idle (1.4s success flash)
///   saving → idle          (server failure)
enum CaptureUiState {
  idle,
  recording,
  holdRecording,
  holdSettling,
  saving,
  justSaved,
}

/// Inline "living" capture module for the dashboard. Capture as mental
/// discharge — not "create a note".
///
/// Three visual states, no screen change:
///  1. Resting — calm surface, contextual prompt, subtle voice + reminder.
///  2. Focus   — text field active, surface expands, tag + reminder row.
///  3. Saved   — brief "Gespeichert ✓", then collapses back to resting.
class CaptureSurface extends StatefulWidget {
  final int captureCount;
  final int inboxCount;
  final String? initialText;
  final ValueListenable<int>? voiceTrigger;

  const CaptureSurface({
    super.key,
    required this.captureCount,
    required this.inboxCount,
    this.initialText,
    this.voiceTrigger,
  });

  @override
  State<CaptureSurface> createState() => _CaptureSurfaceState();
}

class _CaptureSurfaceState extends State<CaptureSurface>
    with SingleTickerProviderStateMixin {
  final _controller = TextEditingController();
  final _tagsController = TextEditingController();
  final _focusNode = FocusNode();
  final _tagsFocusNode = FocusNode();
  final _speech = SpeechService();

  bool _isReminder = false;
  DateTime? _remindAt;
  Timer? _savedTimer;

  /// Macro-state. See [CaptureUiState] for the transition map.
  CaptureUiState _state = CaptureUiState.idle;

  /// Idle-pulse: after 8s of no interaction while at rest, the border
  /// gently breathes to suggest „hier rein". Stops the moment the
  /// surface gets focus or any other state change happens.
  late final AnimationController _idleController;
  Timer? _idleTimer;
  static const _idleDelay = Duration(seconds: 8);

  bool get _isRecording =>
      _state == CaptureUiState.recording ||
      _state == CaptureUiState.holdRecording;

  bool get _focused => _focusNode.hasFocus || _tagsFocusNode.hasFocus;

  void _setState(CaptureUiState next) {
    if (_state == next) return;
    setState(() => _state = next);
    _scheduleIdlePulse();
  }

  void _onFocusChanged() {
    if (!mounted) return;
    setState(() {});
    _scheduleIdlePulse();
  }

  @override
  void initState() {
    super.initState();
    if (widget.initialText != null && widget.initialText!.isNotEmpty) {
      _controller.text = widget.initialText!;
    }
    widget.voiceTrigger?.addListener(_onVoiceTrigger);
    _focusNode.addListener(_onFocusChanged);
    _tagsFocusNode.addListener(_onFocusChanged);
    _idleController = AnimationController(
      vsync: this,
      duration: const Duration(seconds: 2),
    );
    _scheduleIdlePulse();
  }

  void _onVoiceTrigger() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || _speech.isListening) return;
      _toggleVoice();
    });
  }

  /// Cancels any ongoing pulse + restarts the inactivity timer. If the
  /// surface is at rest (`idle` + not focused) when the timer fires,
  /// the pulse begins. Any interaction restarts the timer.
  void _scheduleIdlePulse() {
    _idleTimer?.cancel();
    if (_idleController.isAnimating) {
      _idleController.stop();
      _idleController.value = 0;
    }
    if (_state != CaptureUiState.idle || _focused) return;
    _idleTimer = Timer(_idleDelay, () {
      if (!mounted) return;
      if (_state != CaptureUiState.idle || _focused) return;
      _idleController.repeat(reverse: true);
    });
  }

  @override
  void dispose() {
    widget.voiceTrigger?.removeListener(_onVoiceTrigger);
    _savedTimer?.cancel();
    _idleTimer?.cancel();
    _idleController.dispose();
    _controller.dispose();
    _tagsController.dispose();
    _focusNode.dispose();
    _tagsFocusNode.dispose();
    _speech.dispose();
    super.dispose();
  }

  String get _prompt {
    // Inbox-Druck zuerst (echter Handlungsgrund), dann Tagesleistung,
    // dann tageszeit-abhängige Variante. Statisches Fallback ist die
    // klassische Frage.
    if (widget.inboxCount > 0) {
      return 'Du hast ${widget.inboxCount} unsortierte Gedanken — '
          'oder erfass einen neuen';
    }
    if (widget.captureCount > 0) {
      return 'Heute schon ${widget.captureCount} erfasst. Was noch?';
    }
    final hour = DateTime.now().hour;
    if (hour < 11) return 'Morgenstrahl?';
    if (hour >= 21) return 'Vor dem Schlafen noch?';
    return 'Was geht dir gerade durch den Kopf?';
  }

  void _toggleVoice() {
    if (!SpeechService.isSupported) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Spracheingabe wird auf diesem Gerät nicht unterstützt.'),
          duration: Duration(seconds: 3),
        ),
      );
      return;
    }
    if (_speech.isListening) {
      _speech.stopListening();
      _setState(CaptureUiState.idle);
      return;
    }
    _focusNode.requestFocus();
    _setState(CaptureUiState.recording);
    _speech.startListening(
      onResult: (transcript) {
        if (!mounted) return;
        setState(() {
          final cur = _controller.text;
          _controller.text = cur.isEmpty ? transcript : '$cur $transcript';
          _controller.selection = TextSelection.fromPosition(
            TextPosition(offset: _controller.text.length),
          );
        });
      },
      onEnd: () {
        if (!mounted) return;
        if (_state == CaptureUiState.recording) {
          _setState(CaptureUiState.idle);
        }
      },
      lang: 'de-DE',
    );
  }

  // ── Voice-First: Hold-to-Talk ───────────────────────────────────────────

  void _startHoldToTalk() {
    if (!SpeechService.isSupported) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Spracheingabe wird auf diesem Gerät nicht unterstützt.'),
          duration: Duration(seconds: 3),
        ),
      );
      return;
    }
    _focusNode.unfocus(); // hands-free — no keyboard
    _setState(CaptureUiState.holdRecording);
    _speech.startListening(
      onResult: (transcript) {
        final cur = _controller.text;
        _controller.text = cur.isEmpty ? transcript : '$cur $transcript';
      },
      onEnd: _onHoldSpeechEnd,
      lang: 'de-DE',
    );
  }

  void _endHoldToTalk() {
    if (_state != CaptureUiState.holdRecording) return;
    _setState(CaptureUiState.holdSettling);
    _speech.stopListening();
    // onEnd (_onHoldSpeechEnd) fires once recognition has settled and
    // pushes us either into saving (if we got text) or back to idle.
  }

  void _onHoldSpeechEnd() {
    if (_state != CaptureUiState.holdSettling) {
      // We're already past settling (e.g. another transition kicked in).
      if (mounted) setState(() {});
      return;
    }
    // Speech finished after release — capture immediately if we got text.
    if (_controller.text.trim().isNotEmpty) {
      _handleCapture();
    } else {
      _setState(CaptureUiState.idle);
    }
  }

  /// Sinnvolle Default-Zeit beim Aktivieren ohne Kalender: heute 18:00,
  /// sonst (schon vorbei) morgen 18:00 — passt zur „heute Abend"-Logik.
  DateTime _defaultReminderTime() {
    final now = DateTime.now();
    var t = DateTime(now.year, now.month, now.day, 18, 0);
    if (!t.isAfter(now)) t = t.add(const Duration(days: 1));
    return t;
  }

  /// Tap aufs Reminder-Chip:
  /// - inaktiv → sofort aktivieren (grün) mit Default-Zeit, KEIN Kalender.
  /// - aktiv → Sheet: Zeit ändern (Kalender) oder ausschalten.
  void _onReminderTap() {
    if (!_isReminder) {
      setState(() {
        _isReminder = true;
        _remindAt = _defaultReminderTime();
      });
      return;
    }
    showModalBottomSheet<void>(
      context: context,
      backgroundColor: BrainColors.surfaceLow,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
      ),
      builder: (sheetCtx) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const SizedBox(height: BrainSpacing.sm),
            ListTile(
              leading:
                  Icon(Icons.schedule_rounded, color: BrainColors.onSurface),
              title: Text('Zeit ändern',
                  style: BrainTypography.bodyMd
                      .copyWith(color: BrainColors.onSurface)),
              subtitle: _remindAt != null
                  ? Text(_formatRemindAt(_remindAt!),
                      style: BrainTypography.labelSm)
                  : null,
              onTap: () {
                Navigator.pop(sheetCtx);
                _pickRemindAt();
              },
            ),
            ListTile(
              leading: Icon(Icons.alarm_off_rounded, color: BrainColors.error),
              title: Text('Erinnerung ausschalten',
                  style: BrainTypography.bodyMd
                      .copyWith(color: BrainColors.error)),
              onTap: () {
                Navigator.pop(sheetCtx);
                setState(() {
                  _isReminder = false;
                  _remindAt = null;
                });
              },
            ),
            const SizedBox(height: BrainSpacing.sm),
          ],
        ),
      ),
    );
  }

  Future<void> _pickRemindAt() async {
    final now = DateTime.now();
    final initial = _remindAt ?? now.add(const Duration(hours: 1));
    Widget theme(BuildContext ctx, Widget? child) => Theme(
      data: Theme.of(ctx).copyWith(
        colorScheme: const ColorScheme.dark(
          primary: BrainColors.primary,
          surface: BrainColors.surfaceHigh,
        ),
      ),
      child: child!,
    );
    final date = await showDatePicker(
      context: context,
      initialDate: initial,
      firstDate: now,
      lastDate: now.add(const Duration(days: 365 * 2)),
      builder: theme,
    );
    if (date == null || !mounted) return;
    final time = await showTimePicker(
      context: context,
      initialTime: TimeOfDay.fromDateTime(initial),
      builder: theme,
    );
    if (time == null) return;
    setState(() {
      _isReminder = true;
      _remindAt = DateTime(
        date.year,
        date.month,
        date.day,
        time.hour,
        time.minute,
      );
    });
  }

  String _formatRemindAt(DateTime dt) {
    final l = dt.toLocal();
    String p(int n) => n.toString().padLeft(2, '0');
    return '${l.day}.${l.month}. ${p(l.hour)}:${p(l.minute)}';
  }

  Future<void> _handleCapture() async {
    final text = _controller.text.trim();
    if (text.isEmpty || _state == CaptureUiState.saving) return;

    // Tags are appended as inline #hashtags — keeps the capture-flow
    // (CaptureProvider.capture) untouched; Scribe extracts them server-side.
    final tags = _tagsController.text
        .split(RegExp(r'[,\s]+'))
        .map((t) => t.trim().replaceAll('#', ''))
        .where((t) => t.isNotEmpty)
        .map((t) => '#$t')
        .join(' ');
    final fullText = tags.isEmpty ? text : '$text\n\n$tags';
    final reminderIso = _isReminder && _remindAt != null
        ? _remindAt!.toUtc().toIso8601String()
        : null;

    _setState(CaptureUiState.saving);
    final ok = await context.read<CaptureProvider>().capture(
      fullText,
      remindAtIso: reminderIso,
    );
    if (!mounted) return;

    if (ok) {
      _controller.clear();
      _tagsController.clear();
      _focusNode.unfocus();
      setState(() {
        _isReminder = false;
        _remindAt = null;
      });
      _setState(CaptureUiState.justSaved);
      _savedTimer?.cancel();
      // Plan 2.1: wenn Server ähnliche Notizen gemeldet hat, brauchen
      // wir mehr Zeit zum Lesen+Tappen (~6s). Ohne Hinweis bleibt es
      // bei den knappen 1.4s der reinen „gespeichert"-Bestätigung.
      final hasSimilar = context.read<CaptureProvider>().lastSimilarNotes.isNotEmpty;
      _savedTimer = Timer(
        Duration(milliseconds: hasSimilar ? 6000 : 1400),
        () {
          if (mounted && _state == CaptureUiState.justSaved) {
            _setState(CaptureUiState.idle);
          }
        },
      );
    } else {
      _setState(CaptureUiState.idle);
    }
  }

  @override
  Widget build(BuildContext context) {
    final hasText = _controller.text.trim().isNotEmpty;

    return Padding(
      padding: const EdgeInsets.fromLTRB(
        BrainSpacing.screenPadding,
        BrainSpacing.sm,
        BrainSpacing.screenPadding,
        BrainSpacing.sm,
      ),
      child: AnimatedSize(
        duration: const Duration(milliseconds: 220),
        curve: Curves.easeOutCubic,
        alignment: Alignment.topCenter,
        child: AnimatedBuilder(
          animation: _idleController,
          builder: (context, child) {
            // Idle-Pulse: border alpha schwingt 0 → 0.15 → 0 wenn der Idle-
            // Timer abgelaufen ist (Controller läuft repeat-reverse).
            final pulseAlpha = _idleController.value * 0.15;
            final Color borderColor;
            if (_focused) {
              borderColor = BrainColors.primary.withValues(alpha: 0.40);
            } else if (pulseAlpha > 0) {
              borderColor = BrainColors.primary.withValues(alpha: pulseAlpha);
            } else {
              borderColor = BrainColors.outlineVariant.withValues(alpha: 0.12);
            }
            return Container(
              width: double.infinity,
              padding: const EdgeInsets.all(BrainSpacing.lg),
              decoration: BoxDecoration(
                // Etwas heller als der Rest des Dashboards — hebt Capture
                // visuell raus, ohne ein hard-edge zu sein.
                color: BrainColors.solidSurfaceHigh,
                borderRadius: BrainSpacing.radiusLg,
                border: Border.all(
                  color: borderColor,
                  width: _focused ? 1.4 : 1,
                ),
                boxShadow: _focused
                    ? [
                        BoxShadow(
                          color: BrainColors.captureGlow,
                          blurRadius: 24,
                          offset: const Offset(0, 8),
                        ),
                      ]
                    : null,
              ),
              child: child,
            );
          },
          child: switch (_state) {
            CaptureUiState.holdRecording => _listeningView(),
            CaptureUiState.justSaved => _savedView(),
            _ => _captureView(hasText),
          },
        ),
      ),
    );
  }

  Widget _listeningView() {
    return Row(
      children: [
        Icon(Icons.mic_rounded, size: 22, color: BrainColors.error),
        const SizedBox(width: BrainSpacing.sm),
        Expanded(
          child: Text(
            _controller.text.trim().isEmpty
                ? 'Ich höre zu… loslassen zum Speichern'
                : _controller.text,
            style: BrainTypography.bodyMd.copyWith(
              color: BrainColors.onSurface,
            ),
            maxLines: 3,
            overflow: TextOverflow.ellipsis,
          ),
        ),
      ],
    );
  }

  Widget _savedView() {
    // Plan 2.1: wenn beim Speichern semantische Nachbarn ≥ 0.75 cosine
    // gefunden wurden, hängt unter der „Gespeichert"-Zeile eine
    // optionale „↗ N ähnliche Gedanken existieren — anschauen?"-Zeile.
    // Tap öffnet ein Bottom-Sheet mit den Treffern, Auto-Dismiss nach
    // 6s (siehe _handleCapture). Niemals modal, niemals blockierend.
    final similar = context.watch<CaptureProvider>().lastSimilarNotes;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        Row(
          children: [
            Icon(
              Icons.check_circle_rounded,
              size: 22,
              color: BrainColors.secondary,
            ),
            const SizedBox(width: BrainSpacing.sm),
            Text(
              'Gedanke gespeichert',
              style:
                  BrainTypography.bodyMd.copyWith(color: BrainColors.onSurface),
            ),
          ],
        ),
        if (similar.isNotEmpty) ...[
          const SizedBox(height: BrainSpacing.sm),
          _SimilarNotesHint(
            similar: similar,
            onTap: () => _openSimilarSheet(similar),
          ),
        ],
      ],
    );
  }

  void _openSimilarSheet(List<CaptureSimilar> similar) {
    // Auto-Dismiss-Timer stoppen, sobald der User aktiv interagiert —
    // sonst klappt das Saved-View während er noch im Sheet liest weg.
    _savedTimer?.cancel();
    showModalBottomSheet<void>(
      context: context,
      backgroundColor: BrainColors.solidSurfaceHigh,
      shape: RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(
          top: Radius.circular(BrainSpacing.radiusLg.topLeft.x),
        ),
      ),
      builder: (sheetContext) => _SimilarNotesSheet(
        similar: similar,
        onPick: (s) {
          Navigator.of(sheetContext).pop();
          Navigator.of(context).push(
            MaterialPageRoute(
              builder: (_) => NoteDetailScreen(noteId: s.noteId),
            ),
          );
        },
      ),
    ).whenComplete(() {
      // Nach dem Schließen wieder in den Idle-State — der Saved-View
      // hatte beim Öffnen seinen Lebenszweck bereits erfüllt.
      if (mounted && _state == CaptureUiState.justSaved) {
        _setState(CaptureUiState.idle);
      }
    });
  }

  Widget _captureView(bool hasText) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        // Text field — hint carries the contextual prompt.
        TextField(
          controller: _controller,
          focusNode: _focusNode,
          maxLines: _focused ? null : 2,
          minLines: _focused ? 3 : 1,
          style: BrainTypography.bodyMd.copyWith(
            color: BrainColors.onSurface,
            height: 1.5,
          ),
          cursorColor: BrainColors.primary,
          textInputAction: TextInputAction.newline,
          decoration: InputDecoration(
            hintText: _prompt,
            // Etwas wärmer als outlineVariant (war zu zurückgenommen),
            // damit der Prompt einlädt statt sich zu verstecken.
            hintStyle: BrainTypography.bodyMd.copyWith(
              color: BrainColors.onSurfaceVariant.withValues(alpha: 0.75),
            ),
            border: InputBorder.none,
            isCollapsed: true,
          ),
          onChanged: (_) {
            setState(() {});
            _scheduleIdlePulse(); // jede Tastatureingabe killt den Pulse
          },
        ),

        // Focus-only: optional tags + active reminder pill.
        if (_focused) ...[
          const SizedBox(height: BrainSpacing.sm),
          TextField(
            controller: _tagsController,
            focusNode: _tagsFocusNode,
            style: BrainTypography.bodySm,
            decoration: InputDecoration(
              hintText: 'Tags (optional)',
              hintStyle: BrainTypography.bodySm.copyWith(
                color: BrainColors.outlineVariant.withValues(alpha: 0.7),
              ),
              prefixIcon: Icon(
                Icons.tag_rounded,
                size: 16,
                color: BrainColors.outline,
              ),
              prefixIconConstraints: const BoxConstraints(
                minWidth: 0,
                minHeight: 0,
              ),
              isCollapsed: true,
              contentPadding: const EdgeInsets.only(left: 6),
              border: InputBorder.none,
            ),
          ),
        ],

        const SizedBox(height: BrainSpacing.sm),

        // Control row.
        Row(
          children: [
            _IconChip(
              icon: _isRecording ? Icons.mic_rounded : Icons.mic_none_rounded,
              active: _isRecording,
              // Tap = Diktat ins Feld. Halten = Hold-to-Talk: aufnehmen,
              // loslassen erfasst den Gedanken direkt.
              onTap: _toggleVoice,
              onLongPressStart: _startHoldToTalk,
              onLongPressEnd: _endHoldToTalk,
            ),
            const SizedBox(width: BrainSpacing.sm),
            _ReminderChip(
              active: _isReminder,
              label: _isReminder && _remindAt != null
                  ? _formatRemindAt(_remindAt!)
                  : 'Erinnerung',
              onTap: _onReminderTap,
            ),
            const Spacer(),
            if (hasText)
              GestureDetector(
                onTap: _state == CaptureUiState.saving ? null : _handleCapture,
                child: Container(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 18,
                    vertical: 10,
                  ),
                  decoration: BoxDecoration(
                    gradient: BrainColors.captureGradient,
                    borderRadius: BrainSpacing.radiusFull,
                  ),
                  child: _state == CaptureUiState.saving
                      ? const SizedBox(
                          width: 16,
                          height: 16,
                          child: CircularProgressIndicator(
                            strokeWidth: 2,
                            color: Colors.white,
                          ),
                        )
                      : Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Text(
                              'Erfassen',
                              style: BrainTypography.button.copyWith(
                                color: Colors.white,
                              ),
                            ),
                            const SizedBox(width: 6),
                            const Icon(
                              Icons.north_rounded,
                              size: 16,
                              color: Colors.white,
                            ),
                          ],
                        ),
                ),
              ),
          ],
        ),
      ],
    );
  }
}

class _IconChip extends StatelessWidget {
  final IconData icon;
  final bool active;
  final VoidCallback onTap;
  final VoidCallback? onLongPressStart;
  final VoidCallback? onLongPressEnd;

  const _IconChip({
    required this.icon,
    required this.active,
    required this.onTap,
    this.onLongPressStart,
    this.onLongPressEnd,
  });

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onTap: onTap,
      onLongPressStart: onLongPressStart == null
          ? null
          : (_) => onLongPressStart!(),
      onLongPressEnd: onLongPressEnd == null ? null : (_) => onLongPressEnd!(),
      child: Container(
        width: 44,
        height: 44,
        decoration: BoxDecoration(
          color: active
              ? BrainColors.error.withValues(alpha: 0.18)
              : BrainColors.innerSurface,
          shape: BoxShape.circle,
          boxShadow: active
              ? [
                  BoxShadow(
                    color: BrainColors.error.withValues(alpha: 0.30),
                    blurRadius: 12,
                    offset: const Offset(0, 4),
                  ),
                ]
              : null,
        ),
        child: Icon(
          icon,
          size: 20,
          color: active ? BrainColors.error : BrainColors.onSurfaceVariant,
        ),
      ),
    );
  }
}

class _ReminderChip extends StatelessWidget {
  final bool active;
  final String label;
  final VoidCallback onTap;

  const _ReminderChip({
    required this.active,
    required this.label,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final color = active ? BrainColors.secondary : BrainColors.onSurfaceVariant;
    return GestureDetector(
      onTap: onTap,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
        decoration: BoxDecoration(
          color: active
              ? BrainColors.secondary.withValues(alpha: 0.15)
              : BrainColors.innerSurface,
          borderRadius: BrainSpacing.radiusFull,
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(
              active ? Icons.alarm_on_rounded : Icons.alarm_add_outlined,
              size: 15,
              color: color,
            ),
            const SizedBox(width: 5),
            Text(label, style: BrainTypography.labelSm.copyWith(color: color)),
          ],
        ),
      ),
    );
  }
}


/// Plan 2.1: schmale, optionale Zeile unter „Gespeichert". Sagt nur
/// wie viele Nachbarn ≥ 0.75 cosine existieren — kein Titel-Spoiler,
/// damit der User die Tiefe selbst entscheidet (Tap fürs Bottom-Sheet).
class _SimilarNotesHint extends StatelessWidget {
  final List<CaptureSimilar> similar;
  final VoidCallback onTap;

  const _SimilarNotesHint({required this.similar, required this.onTap});

  @override
  Widget build(BuildContext context) {
    final n = similar.length;
    final label = n == 1
        ? '1 ähnlicher Gedanke existiert'
        : '$n ähnliche Gedanken existieren';
    return InkWell(
      onTap: onTap,
      borderRadius: BrainSpacing.radiusSm,
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 4),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(
              Icons.north_east_rounded,
              size: 16,
              color: BrainColors.onSurfaceVariant,
            ),
            const SizedBox(width: 6),
            Text(
              '$label — anschauen?',
              style: BrainTypography.bodySm.copyWith(
                color: BrainColors.onSurfaceVariant,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

/// Bottom-Sheet mit den semantischen Nachbarn der gerade gespeicherten
/// Notiz. Tap auf einen Eintrag → Note-Detail. Sheet schließt sich,
/// und der Saved-View kehrt zu Idle zurück (siehe whenComplete im
/// Aufrufer). Maximal 3 Einträge, einheitliche Höhe pro Row.
class _SimilarNotesSheet extends StatelessWidget {
  final List<CaptureSimilar> similar;
  final ValueChanged<CaptureSimilar> onPick;

  const _SimilarNotesSheet({required this.similar, required this.onPick});

  @override
  Widget build(BuildContext context) {
    return SafeArea(
      child: Padding(
        padding: const EdgeInsets.fromLTRB(
          BrainSpacing.lg,
          BrainSpacing.lg,
          BrainSpacing.lg,
          BrainSpacing.md,
        ),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'Schon mal gedacht?',
              style: BrainTypography.titleMd.copyWith(
                color: BrainColors.onSurface,
              ),
            ),
            const SizedBox(height: BrainSpacing.xs),
            Text(
              'Semantisch nah an dem was du gerade gespeichert hast.',
              style: BrainTypography.bodySm.copyWith(
                color: BrainColors.onSurfaceVariant,
              ),
            ),
            const SizedBox(height: BrainSpacing.md),
            for (final s in similar)
              InkWell(
                onTap: () => onPick(s),
                borderRadius: BrainSpacing.radiusSm,
                child: Padding(
                  padding: const EdgeInsets.symmetric(vertical: 10),
                  child: Row(
                    children: [
                      Expanded(
                        child: Text(
                          s.title,
                          style: BrainTypography.bodyMd.copyWith(
                            color: BrainColors.onSurface,
                          ),
                          maxLines: 2,
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                      const SizedBox(width: BrainSpacing.sm),
                      Icon(
                        Icons.chevron_right_rounded,
                        size: 20,
                        color: BrainColors.onSurfaceVariant,
                      ),
                    ],
                  ),
                ),
              ),
          ],
        ),
      ),
    );
  }
}
