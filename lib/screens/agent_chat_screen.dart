import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../models/note_codec.dart';
import '../models/note_model.dart';
import '../providers/chat_provider.dart';
import '../providers/vault_provider.dart';
import '../theme/brain_colors.dart';
import '../theme/brain_spacing.dart';
import '../theme/brain_typography.dart';
import '../widgets/brain_input.dart';
import '../widgets/chat_bubble.dart';

class AgentChatScreen extends StatefulWidget {
  const AgentChatScreen({super.key});

  @override
  State<AgentChatScreen> createState() => _AgentChatScreenState();
}

class _AgentChatScreenState extends State<AgentChatScreen> {
  final _controller = TextEditingController();
  final _scrollCtrl = ScrollController();
  int _lastMessageCount = 0;
  bool _wasTyping = false;

  static const _folders = [
    ParaCategory.inbox,
    ParaCategory.projects,
    ParaCategory.areas,
    ParaCategory.resources,
    ParaCategory.friends,
    ParaCategory.archive,
  ];

  static const _suggestions = [
    'Was habe ich diese Woche erfasst?',
    'Welche Ideen hängen zusammen?',
    'Was sind meine offenen Projekte?',
    'Was habe ich zuletzt über Freunde notiert?',
  ];

  @override
  void dispose() {
    _controller.dispose();
    _scrollCtrl.dispose();
    super.dispose();
  }

  void _scrollToBottom() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_scrollCtrl.hasClients) {
        _scrollCtrl.animateTo(
          _scrollCtrl.position.maxScrollExtent,
          duration: const Duration(milliseconds: 300),
          curve: Curves.easeOut,
        );
      }
    });
  }

  Future<void> _send(ChatProvider chat) async {
    final text = _controller.text;
    if (text.trim().isEmpty) return;
    _controller.clear();
    await chat.sendMessage(text);
    _scrollToBottom();
  }

  @override
  Widget build(BuildContext context) {
    final chat = context.watch<ChatProvider>();
    final wings = context.watch<VaultProvider>().wings;

    final msgCount = chat.messages.length;
    if (msgCount != _lastMessageCount || (chat.typing && !_wasTyping)) {
      _lastMessageCount = msgCount;
      _wasTyping = chat.typing;
      if (msgCount > 0 || chat.typing) {
        _scrollToBottom();
      }
    } else {
      _wasTyping = chat.typing;
    }

    return Scaffold(
      backgroundColor: BrainColors.base,
      appBar: AppBar(
        backgroundColor: BrainColors.base,
        elevation: 0,
        leading: IconButton(
          icon: const Icon(Icons.arrow_back_rounded),
          onPressed: () => Navigator.pop(context),
        ),
        title: Text('Frag dein Gehirn', style: BrainTypography.titleMd),
        actions: [
          if (chat.messages.isNotEmpty)
            IconButton(
              icon: const Icon(Icons.delete_sweep_outlined),
              tooltip: 'Verlauf löschen',
              onPressed: () => context.read<ChatProvider>().clearHistory(),
            ),
        ],
      ),
      body: Column(
        children: [
          // Zero-friction auto-routing hint
          Padding(
            padding: const EdgeInsets.fromLTRB(
              BrainSpacing.screenPadding,
              0,
              BrainSpacing.screenPadding,
              BrainSpacing.sm,
            ),
            child: Align(
              alignment: Alignment.centerLeft,
              child: Text(
                'Erkennt automatisch, ob du suchst, Muster findest oder einen Überblick brauchst.',
                style: BrainTypography.labelSm.copyWith(
                  color: BrainColors.onSurfaceVariant,
                ),
              ),
            ),
          ),

          // Scope filters: Bereich + Sammlung
          SizedBox(
            height: 36,
            child: ListView(
              scrollDirection: Axis.horizontal,
              padding: BrainSpacing.paddingScreen,
              children: [
                PopupMenuButton<ParaCategory?>(
                  color: BrainColors.surfaceHigh,
                  onSelected: context.read<ChatProvider>().setFolderScope,
                  itemBuilder: (ctx) => [
                    PopupMenuItem(
                      value: null,
                      onTap: () =>
                          ctx.read<ChatProvider>().setFolderScope(null),
                      child: const Text('Alle Bereiche'),
                    ),
                    ..._folders.map(
                      (f) => PopupMenuItem(
                        value: f,
                        child: Text(folderLabel(f)),
                      ),
                    ),
                  ],
                  child: Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 10,
                      vertical: 5,
                    ),
                    decoration: BoxDecoration(
                      color: chat.folderScope != null
                          ? BrainColors.secondary.withValues(alpha: 0.15)
                          : BrainColors.surfaceHigh,
                      borderRadius: BrainSpacing.radiusFull,
                    ),
                    child: Text(
                      chat.folderScope != null
                          ? folderLabel(chat.folderScope!)
                          : 'Bereich',
                      style: BrainTypography.labelSm.copyWith(
                        color: chat.folderScope != null
                            ? BrainColors.secondary
                            : BrainColors.onSurfaceVariant,
                      ),
                    ),
                  ),
                ),
                if (wings.isNotEmpty) ...[
                  const SizedBox(width: BrainSpacing.sm),
                  PopupMenuButton<String?>(
                    color: BrainColors.surfaceHigh,
                    onSelected: context.read<ChatProvider>().setWingScope,
                    itemBuilder: (ctx) => [
                      PopupMenuItem(
                        value: null,
                        onTap: () =>
                            ctx.read<ChatProvider>().setWingScope(null),
                        child: const Text('Alle Sammlungen'),
                      ),
                      ...wings.map(
                        (w) => PopupMenuItem(
                          value: w['wing'] as String,
                          child: Text(w['display'] as String),
                        ),
                      ),
                    ],
                    child: Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 10,
                        vertical: 5,
                      ),
                      decoration: BoxDecoration(
                        color: chat.wingScope != null
                            ? BrainColors.primary.withValues(alpha: 0.12)
                            : BrainColors.surfaceHigh,
                        borderRadius: BrainSpacing.radiusFull,
                      ),
                      child: Text(
                        chat.wingScope != null
                            ? chat.wingScope!
                                .split('-')
                                .map((w) => w.isEmpty
                                    ? w
                                    : w[0].toUpperCase() + w.substring(1))
                                .join(' ')
                            : 'Sammlung',
                        style: BrainTypography.labelSm.copyWith(
                          color: chat.wingScope != null
                              ? BrainColors.primary
                              : BrainColors.onSurfaceVariant,
                        ),
                      ),
                    ),
                  ),
                ],
              ],
            ),
          ),

          // Messages / empty state
          Expanded(
            child: chat.messages.isEmpty && !chat.typing
                ? _EmptyState(
                    suggestions: _suggestions,
                    onTap: (q) {
                      _controller.text = q;
                      _send(context.read<ChatProvider>());
                    },
                  )
                : ListView.builder(
                    controller: _scrollCtrl,
                    padding: BrainSpacing.paddingScreen,
                    itemCount: chat.messages.length + (chat.typing ? 1 : 0),
                    itemBuilder: (_, i) {
                      if (chat.typing && i == chat.messages.length) {
                        return const TypingIndicator();
                      }
                      final m = chat.messages[i];
                      return ChatBubble(
                        content: m.content,
                        isUser: m.role == 'user',
                        agentName: m.agentName,
                      );
                    },
                  ),
          ),

          if (chat.error != null)
            Padding(
              padding: const EdgeInsets.symmetric(
                horizontal: BrainSpacing.screenPadding,
                vertical: 4,
              ),
              child: Text(
                chat.error!,
                style: BrainTypography.labelSm.copyWith(
                  color: BrainColors.error,
                ),
              ),
            ),

          // Input bar
          SafeArea(
            top: false,
            child: Padding(
              padding: const EdgeInsets.fromLTRB(
                BrainSpacing.screenPadding,
                BrainSpacing.sm,
                BrainSpacing.screenPadding,
                BrainSpacing.md,
              ),
              child: Row(
                children: [
                  Expanded(
                    child: BrainInput(
                      controller: _controller,
                      hint: 'Stell eine Frage an dein Wissen...',
                      onSubmitted: (_) => _send(context.read<ChatProvider>()),
                    ),
                  ),
                  const SizedBox(width: BrainSpacing.sm),
                  GestureDetector(
                    onTap: () => _send(context.read<ChatProvider>()),
                    child: Container(
                      width: 44,
                      height: 44,
                      decoration: BoxDecoration(
                        color: BrainColors.primary,
                        borderRadius: BrainSpacing.radiusFull,
                      ),
                      child: const Icon(
                        Icons.arrow_upward_rounded,
                        color: BrainColors.onPrimary,
                        size: 20,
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

class _EmptyState extends StatelessWidget {
  final List<String> suggestions;
  final ValueChanged<String> onTap;

  const _EmptyState({required this.suggestions, required this.onTap});

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: BrainSpacing.paddingScreen,
      child: Column(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          Icon(
            Icons.auto_awesome_rounded,
            size: 36,
            color: BrainColors.primary.withValues(alpha: 0.7),
          ),
          const SizedBox(height: BrainSpacing.md),
          Text(
            'Was möchtest du wissen?',
            style: BrainTypography.headlineSm,
          ),
          const SizedBox(height: BrainSpacing.lg),
          Wrap(
            spacing: BrainSpacing.sm,
            runSpacing: BrainSpacing.sm,
            alignment: WrapAlignment.center,
            children: suggestions
                .map(
                  (s) => GestureDetector(
                    onTap: () => onTap(s),
                    child: Container(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 14,
                        vertical: 10,
                      ),
                      decoration: BoxDecoration(
                        color: BrainColors.surfaceLow,
                        borderRadius: BrainSpacing.radiusMd,
                        border: Border.all(
                          color: BrainColors.outlineVariant.withValues(
                            alpha: 0.2,
                          ),
                        ),
                      ),
                      child: Text(s, style: BrainTypography.bodySm),
                    ),
                  ),
                )
                .toList(),
          ),
        ],
      ),
    );
  }
}
