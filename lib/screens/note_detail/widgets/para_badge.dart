import 'package:flutter/material.dart';

import '../../../models/note_codec.dart';
import '../../../models/note_model.dart';
import '../../../theme/brain_colors.dart';
import '../../../theme/brain_spacing.dart';
import '../../../theme/brain_typography.dart';

/// Bereichs-Badge (Eingang / Projekte / Alltag / Wissen / Freunde / Archiv).
class ParaBadge extends StatelessWidget {
  final ParaCategory para;
  final bool editable;
  final ValueChanged<ParaCategory> onChanged;

  const ParaBadge({
    super.key,
    required this.para,
    required this.editable,
    required this.onChanged,
  });

  static const _order = [
    ParaCategory.inbox,
    ParaCategory.projects,
    ParaCategory.areas,
    ParaCategory.resources,
    ParaCategory.friends,
    ParaCategory.archive,
  ];

  @override
  Widget build(BuildContext context) {
    final label = folderLabel(para);

    final badge = Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
      decoration: BoxDecoration(
        color: BrainColors.surfaceHigh,
        borderRadius: BrainSpacing.radiusFull,
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(label, style: BrainTypography.labelSm),
          if (editable) ...[
            const SizedBox(width: 4),
            Icon(Icons.arrow_drop_down_rounded,
                size: 16, color: BrainColors.outline),
          ],
        ],
      ),
    );

    if (!editable) return badge;

    return PopupMenuButton<ParaCategory>(
      color: BrainColors.surfaceHigh,
      onSelected: onChanged,
      itemBuilder: (_) => _order
          .map((p) => PopupMenuItem(value: p, child: Text(folderLabel(p))))
          .toList(),
      child: badge,
    );
  }
}
