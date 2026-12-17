import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../providers/vault_provider.dart';
import '../models/note_model.dart';
import '../theme/brain_colors.dart';
import '../theme/brain_spacing.dart';
import '../theme/brain_typography.dart';
import '../services/api_service.dart';
import '../widgets/brain_button.dart';
import '../widgets/glass_card_surface.dart';
import '../widgets/hall_badge.dart';
import 'note_detail_screen.dart';

class InboxScreen extends StatefulWidget {
  const InboxScreen({super.key});

  @override
  State<InboxScreen> createState() => _InboxScreenState();
}

class _InboxScreenState extends State<InboxScreen> {
  bool _triaging = false;

  Future<void> _triageAll(VaultProvider vault) async {
    if (_triaging) return;
    setState(() => _triaging = true);

    final snapshot = List<Note>.from(vault.inboxNotes);
    final count = snapshot.length;

    // Fire server-side Sorter (background task — moves notes out of 00-Inbox).
    // Do NOT race with client-side PUT /vault/notes on the old 00-Inbox paths.
    final started = await ApiService.instance.triageAll();

    if (started) {
      await Future.delayed(const Duration(milliseconds: 1500));
      if (mounted) {
        await vault.refresh();
      }
    }

    if (mounted) {
      setState(() => _triaging = false);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            started
                ? '$count Gedanke${count == 1 ? '' : 'n'} zur Sortierung gesendet'
                : 'Sortieren fehlgeschlagen — Server nicht erreichbar.',
            style: BrainTypography.bodyMd.copyWith(
              color: BrainColors.onSurface,
            ),
          ),
          backgroundColor: BrainColors.surfaceHigh,
          behavior: SnackBarBehavior.floating,
          duration: const Duration(seconds: 3),
        ),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final vault = context.watch<VaultProvider>();
    final inbox = vault.inboxNotes;

    return SafeArea(
      bottom: false,
      child: Padding(
        padding: const EdgeInsets.only(top: BrainSpacing.md),
        child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // Header
          Padding(
            padding: BrainSpacing.paddingScreen,
            child: Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Text('Eingang', style: BrainTypography.displayMd),
                Text(
                  '${inbox.length} Gedanke${inbox.length == 1 ? '' : 'n'}',
                  style: BrainTypography.bodySm,
                ),
              ],
            ),
          ),

          // Triage All button — at the top when inbox has items
          if (inbox.isNotEmpty) ...[
            const SizedBox(height: BrainSpacing.md),
            Padding(
              padding: BrainSpacing.paddingScreen,
              child: SizedBox(
                width: double.infinity,
                child: BrainButton(
                  label: _triaging
                      ? 'Sortiert...'
                      : 'Alle sortieren — KI ordnet alles',
                  icon: Icons.auto_fix_high_rounded,
                  variant: BrainButtonVariant.secondary,
                  loading: _triaging,
                  onPressed: _triaging ? null : () => _triageAll(vault),
                ),
              ),
            ),
          ],

          const SizedBox(height: BrainSpacing.md),

          inbox.isEmpty
              ? Expanded(child: _EmptyInbox())
              : Expanded(
                  child: ListView.separated(
                    padding: BrainSpacing.paddingScreen,
                    itemCount: inbox.length,
                    separatorBuilder: (_, _x) =>
                        const SizedBox(height: BrainSpacing.sm),
                    itemBuilder: (_, i) => _InboxCard(note: inbox[i]),
                  ),
                ),

          SizedBox(height: BrainSpacing.bottomNavHeight),
        ],
      ),
      ),
    );
  }
}

class _EmptyInbox extends StatelessWidget {
  @override
  Widget build(BuildContext context) {
    return Center(
      child: Column(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          Icon(
            Icons.check_circle_outline_rounded,
            size: 56,
            color: BrainColors.secondary.withValues(alpha: 0.6),
          ),
          const SizedBox(height: BrainSpacing.md),
          Text(
            'Alles erledigt',
            style: BrainTypography.headlineSm.copyWith(
              color: BrainColors.onSurfaceVariant,
            ),
          ),
          const SizedBox(height: BrainSpacing.xs),
          Text(
            'Alle Gedanken wurden verarbeitet',
            style: BrainTypography.bodySm,
          ),
        ],
      ),
    );
  }
}

class _InboxCard extends StatelessWidget {
  final Note note;

  const _InboxCard({required this.note});

  @override
  Widget build(BuildContext context) {
    final vault = context.read<VaultProvider>();

    return Dismissible(
      key: Key(note.id),
      background: _SwipeBg(
        color: BrainColors.errorContainer,
        icon: Icons.archive_outlined,
        label: 'Archivieren',
        alignment: Alignment.centerLeft,
      ),
      secondaryBackground: _SwipeBg(
        color: BrainColors.primary.withValues(alpha: 0.20),
        icon: Icons.drive_file_move_outlined,
        label: 'Ablegen',
        alignment: Alignment.centerRight,
      ),
      onDismissed: (dir) {
        if (dir == DismissDirection.startToEnd) {
          vault.archiveNote(note.id);
        } else {
          vault.processNote(note.id);
        }
      },
      child: GlassCardSurface(
        tintColor: hallColor(note.hall),
        onTap: () => Navigator.push(
          context,
          MaterialPageRoute(builder: (_) => NoteDetailScreen(noteId: note.id)),
        ),
        child: SizedBox(
          width: double.infinity,
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  note.title,
                  style: BrainTypography.bodyMd.copyWith(
                    fontWeight: FontWeight.w600,
                    color: BrainColors.onSurface,
                  ),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
                if (note.excerpt.isNotEmpty) ...[
                  const SizedBox(height: 3),
                  Text(
                    note.excerpt,
                    style: BrainTypography.bodySm,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                ],
                const SizedBox(height: BrainSpacing.xs),
                Text(
                  'Erfasst ${note.relativeTime}',
                  style: BrainTypography.bodySm.copyWith(
                    fontSize: 11,
                    color: BrainColors.onSurfaceVariant.withValues(alpha: 0.50),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _SwipeBg extends StatelessWidget {
  final Color color;
  final IconData icon;
  final String label;
  final Alignment alignment;

  const _SwipeBg({
    required this.color,
    required this.icon,
    required this.label,
    required this.alignment,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: BrainSpacing.lg),
      decoration: BoxDecoration(
        color: color,
        borderRadius: BrainSpacing.radiusMd,
      ),
      alignment: alignment,
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 18, color: BrainColors.onSurface),
          const SizedBox(width: 6),
          Text(
            label,
            style: BrainTypography.labelSm.copyWith(
              color: BrainColors.onSurface,
            ),
          ),
        ],
      ),
    );
  }
}
