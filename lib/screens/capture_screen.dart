import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../providers/vault_provider.dart';
import '../theme/brain_colors.dart';
import '../theme/brain_spacing.dart';
import '../theme/brain_typography.dart';
import '../widgets/capture_surface.dart';

/// Focused capture tab — reuses the single unified [CaptureSurface] so
/// Dashboard capture and the MIC tab always share identical capabilities
/// (voice, hold-to-talk, tags, reminder chip, similar-notes confirmation).
class CaptureScreen extends StatelessWidget {
  final String? initialText;
  final ValueListenable<int>? voiceTrigger;

  const CaptureScreen({super.key, this.initialText, this.voiceTrigger});

  @override
  Widget build(BuildContext context) {
    final vault = context.watch<VaultProvider>();
    final today = DateTime.now();
    final todayCount = vault.notes
        .where(
          (n) =>
              n.created.year == today.year &&
              n.created.month == today.month &&
              n.created.day == today.day,
        )
        .length;

    return SafeArea(
      bottom: false,
      child: SingleChildScrollView(
        padding: EdgeInsets.fromLTRB(
          BrainSpacing.screenPadding,
          BrainSpacing.lg,
          BrainSpacing.screenPadding,
          BrainSpacing.bottomNavHeight + BrainSpacing.xl,
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text('Erfassen', style: BrainTypography.displayMd),
            const SizedBox(height: BrainSpacing.xs),
            Text(
              'Sprich oder tippe drauf los — Nemotron ordnet den Gedanken automatisch ein.',
              style: BrainTypography.bodySm.copyWith(
                color: BrainColors.onSurfaceVariant,
              ),
            ),
            const SizedBox(height: BrainSpacing.lg),
            CaptureSurface(
              captureCount: todayCount,
              inboxCount: vault.status.inboxCount,
              initialText: initialText,
              voiceTrigger: voiceTrigger,
            ),
          ],
        ),
      ),
    );
  }
}
