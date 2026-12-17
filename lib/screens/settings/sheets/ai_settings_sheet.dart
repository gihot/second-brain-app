import 'package:flutter/material.dart';

import '../../../services/api_service.dart';
import '../../../theme/brain_colors.dart';
import '../../../theme/brain_spacing.dart';
import '../../../theme/brain_typography.dart';

/// Hybrid-BYOM AI Settings Sheet: lets the user inspect server defaults and
/// optionally configure their own Nemotron 3.5 Decision 8B, BYOM text LLM
/// (Bonsai / OpenRouter / Ollama / LM Studio), and embedding endpoints.
class AISettingsSheet extends StatefulWidget {
  const AISettingsSheet({super.key});

  @override
  State<AISettingsSheet> createState() => _AISettingsSheetState();
}

class _AISettingsSheetState extends State<AISettingsSheet> {
  final _decUrlCtrl = TextEditingController();
  final _decModelCtrl = TextEditingController();
  final _decKeyCtrl = TextEditingController();

  final _llmUrlCtrl = TextEditingController();
  final _llmModelCtrl = TextEditingController();
  final _llmKeyCtrl = TextEditingController();

  final _embUrlCtrl = TextEditingController();
  final _embModelCtrl = TextEditingController();
  final _embKeyCtrl = TextEditingController();

  bool _loading = true;
  bool _saving = false;
  bool _testing = false;
  Map<String, dynamic>? _current;
  Map<String, dynamic>? _testResult;
  String? _statusMsg;

  @override
  void initState() {
    super.initState();
    _load();
  }

  @override
  void dispose() {
    _decUrlCtrl.dispose();
    _decModelCtrl.dispose();
    _decKeyCtrl.dispose();
    _llmUrlCtrl.dispose();
    _llmModelCtrl.dispose();
    _llmKeyCtrl.dispose();
    _embUrlCtrl.dispose();
    _embModelCtrl.dispose();
    _embKeyCtrl.dispose();
    super.dispose();
  }

  Future<void> _load() async {
    final data = await ApiService.instance.getAISettings();
    if (!mounted) return;
    setState(() {
      _loading = false;
      _current = data;
      if (data != null) {
        final dec = data['decision'] as Map<String, dynamic>? ?? {};
        final llm = data['llm'] as Map<String, dynamic>? ?? {};
        final emb = data['embedding'] as Map<String, dynamic>? ?? {};
        _decUrlCtrl.text = dec['api_url'] as String? ?? '';
        _decModelCtrl.text = dec['model'] as String? ?? '';
        _llmUrlCtrl.text = llm['base_url'] as String? ?? '';
        _llmModelCtrl.text = llm['model'] as String? ?? '';
        _embUrlCtrl.text = emb['base_url'] as String? ?? '';
        _embModelCtrl.text = emb['model'] as String? ?? '';
      }
    });
  }

  Future<void> _save() async {
    setState(() {
      _saving = true;
      _statusMsg = null;
    });
    final payload = <String, String?>{
      'decision_api_url': _decUrlCtrl.text.trim(),
      'decision_model': _decModelCtrl.text.trim(),
      'llm_base_url': _llmUrlCtrl.text.trim(),
      'llm_model': _llmModelCtrl.text.trim(),
      'embedding_base_url': _embUrlCtrl.text.trim(),
      'embedding_model': _embModelCtrl.text.trim(),
    };
    if (_decKeyCtrl.text.trim().isNotEmpty) {
      payload['decision_api_key'] = _decKeyCtrl.text.trim();
    }
    if (_llmKeyCtrl.text.trim().isNotEmpty) {
      payload['llm_api_key'] = _llmKeyCtrl.text.trim();
    }
    if (_embKeyCtrl.text.trim().isNotEmpty) {
      payload['embedding_api_key'] = _embKeyCtrl.text.trim();
    }

    final updated = await ApiService.instance.updateAISettings(payload);
    if (!mounted) return;
    setState(() {
      _saving = false;
      if (updated != null) {
        _current = updated;
        _decKeyCtrl.clear();
        _llmKeyCtrl.clear();
        _embKeyCtrl.clear();
        _statusMsg = 'KI-Einstellungen gespeichert.';
      } else {
        _statusMsg = 'Speichern fehlgeschlagen — Server nicht erreichbar.';
      }
    });
  }

  Future<void> _runTest() async {
    setState(() {
      _testing = true;
      _testResult = null;
      _statusMsg = null;
    });
    final res = await ApiService.instance.testAISettings();
    if (!mounted) return;
    setState(() {
      _testing = false;
      _testResult = res;
      if (res == null) {
        _statusMsg = 'Verbindungstest fehlgeschlagen.';
      }
    });
  }

  @override
  Widget build(BuildContext context) {
    final dec = _current?['decision'] as Map<String, dynamic>? ?? {};
    final llm = _current?['llm'] as Map<String, dynamic>? ?? {};
    final emb = _current?['embedding'] as Map<String, dynamic>? ?? {};

    return SafeArea(
      child: Padding(
        padding: EdgeInsets.fromLTRB(
          BrainSpacing.screenPadding,
          BrainSpacing.md,
          BrainSpacing.screenPadding,
          MediaQuery.of(context).viewInsets.bottom + BrainSpacing.lg,
        ),
        child: _loading
            ? const SizedBox(
                height: 180,
                child: Center(child: CircularProgressIndicator()),
              )
            : SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Row(
                      children: [
                        Expanded(
                          child: Text(
                            'KI-Modelle (BYOM)',
                            style: BrainTypography.titleMd,
                          ),
                        ),
                        IconButton(
                          icon: const Icon(Icons.close_rounded),
                          onPressed: () => Navigator.pop(context),
                        ),
                      ],
                    ),
                    Text(
                      'Leere Felder nutzen automatisch die Server-Standards. '
                      'Du kannst jederzeit eigene Endpoints (OpenRouter, NVIDIA NIM, '
                      'lokales Ollama oder Bonsai) eintragen.',
                      style: BrainTypography.bodySm,
                    ),
                    const SizedBox(height: BrainSpacing.md),

                    _SlotCard(
                      title: 'Entscheidungs-KI (Nemotron 8B)',
                      subtitle:
                          'Aktiv: ${dec['effective_model'] ?? '-'} · '
                          '${dec['enabled'] == true ? 'bereit' : 'inaktiv'}',
                      urlCtrl: _decUrlCtrl,
                      urlHint: 'https://integrate.api.nvidia.com/v1/systemone',
                      modelCtrl: _decModelCtrl,
                      modelHint: 'nvidia/nemotron-3.5-decision-8b',
                      keyCtrl: _decKeyCtrl,
                      hasUserKey: dec['has_user_key'] == true,
                    ),
                    const SizedBox(height: BrainSpacing.md),

                    _SlotCard(
                      title: 'Text-KI (Bonsai / BYOM)',
                      subtitle:
                          'Aktiv: ${llm['effective_model'] ?? '-'} · '
                          '${llm['enabled'] == true ? 'bereit' : 'inaktiv'}',
                      urlCtrl: _llmUrlCtrl,
                      urlHint: 'https://openrouter.ai/api/v1 oder http://localhost:11434/v1',
                      modelCtrl: _llmModelCtrl,
                      modelHint: 'z. B. qwen/qwen3-8b oder bonsai:8b',
                      keyCtrl: _llmKeyCtrl,
                      hasUserKey: llm['has_user_key'] == true,
                    ),
                    const SizedBox(height: BrainSpacing.md),

                    _SlotCard(
                      title: 'Semantische Suche (Embeddings)',
                      subtitle:
                          'Aktiv: ${emb['effective_model'] ?? '-'} · '
                          '${emb['enabled'] == true ? 'bereit' : 'nur Volltext'}',
                      urlCtrl: _embUrlCtrl,
                      urlHint: 'Optionaler OpenAI-kompatibler Endpoint',
                      modelCtrl: _embModelCtrl,
                      modelHint: 'text-embedding-3-small',
                      keyCtrl: _embKeyCtrl,
                      hasUserKey: emb['has_user_key'] == true,
                    ),

                    if (_testResult != null) ...[
                      const SizedBox(height: BrainSpacing.md),
                      _TestResultBanner(result: _testResult!),
                    ],

                    if (_statusMsg != null) ...[
                      const SizedBox(height: BrainSpacing.sm),
                      Text(
                        _statusMsg!,
                        style: BrainTypography.labelSm.copyWith(
                          color: BrainColors.secondary,
                        ),
                      ),
                    ],

                    const SizedBox(height: BrainSpacing.md),
                    Row(
                      children: [
                        Expanded(
                          child: OutlinedButton(
                            onPressed: _testing ? null : _runTest,
                            child: Text(_testing ? 'Teste...' : 'Verbindung testen'),
                          ),
                        ),
                        const SizedBox(width: BrainSpacing.sm),
                        Expanded(
                          child: FilledButton(
                            onPressed: _saving ? null : _save,
                            style: FilledButton.styleFrom(
                              backgroundColor: BrainColors.primary,
                            ),
                            child: Text(
                              _saving ? 'Speichert...' : 'Speichern',
                              style: BrainTypography.button.copyWith(
                                color: BrainColors.onPrimary,
                              ),
                            ),
                          ),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
      ),
    );
  }
}

class _SlotCard extends StatelessWidget {
  final String title;
  final String subtitle;
  final TextEditingController urlCtrl;
  final String urlHint;
  final TextEditingController modelCtrl;
  final String modelHint;
  final TextEditingController keyCtrl;
  final bool hasUserKey;

  const _SlotCard({
    required this.title,
    required this.subtitle,
    required this.urlCtrl,
    required this.urlHint,
    required this.modelCtrl,
    required this.modelHint,
    required this.keyCtrl,
    required this.hasUserKey,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(BrainSpacing.md),
      decoration: BoxDecoration(
        color: BrainColors.surfaceLow,
        borderRadius: BrainSpacing.radiusMd,
        border: Border.all(
          color: BrainColors.outlineVariant.withValues(alpha: 0.18),
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(title, style: BrainTypography.bodyMd.copyWith(fontWeight: FontWeight.w600)),
          const SizedBox(height: 2),
          Text(
            subtitle,
            style: BrainTypography.labelSm.copyWith(color: BrainColors.onSurfaceVariant),
          ),
          const SizedBox(height: BrainSpacing.sm),
          TextField(
            controller: urlCtrl,
            style: BrainTypography.bodySm,
            decoration: InputDecoration(
              labelText: 'Endpoint-URL (optional)',
              hintText: urlHint,
              isDense: true,
            ),
          ),
          const SizedBox(height: BrainSpacing.xs),
          TextField(
            controller: modelCtrl,
            style: BrainTypography.bodySm,
            decoration: InputDecoration(
              labelText: 'Modell-ID (optional)',
              hintText: modelHint,
              isDense: true,
            ),
          ),
          const SizedBox(height: BrainSpacing.xs),
          TextField(
            controller: keyCtrl,
            obscureText: true,
            style: BrainTypography.bodySm,
            decoration: InputDecoration(
              labelText: hasUserKey ? 'API-Key (hinterlegt — neu zum Überschreiben)' : 'API-Key (optional)',
              isDense: true,
            ),
          ),
        ],
      ),
    );
  }
}

class _TestResultBanner extends StatelessWidget {
  final Map<String, dynamic> result;
  const _TestResultBanner({required this.result});

  @override
  Widget build(BuildContext context) {
    final dec = result['decision'] as Map<String, dynamic>? ?? {};
    final llm = result['llm'] as Map<String, dynamic>? ?? {};
    return Container(
      padding: const EdgeInsets.all(BrainSpacing.sm),
      decoration: BoxDecoration(
        color: BrainColors.surfaceHigh,
        borderRadius: BrainSpacing.radiusSm,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Nemotron 8B: ${dec['ok'] == true ? 'OK ✓' : (dec['enabled'] == true ? 'Fehler ✗' : 'nicht konfiguriert')}',
            style: BrainTypography.labelSm.copyWith(
              color: dec['ok'] == true ? BrainColors.secondary : BrainColors.tertiary,
            ),
          ),
          const SizedBox(height: 2),
          Text(
            'Text-KI (BYOM): ${llm['ok'] == true ? 'OK ✓' : (llm['enabled'] == true ? 'Fehler ✗' : 'nicht konfiguriert')}',
            style: BrainTypography.labelSm.copyWith(
              color: llm['ok'] == true ? BrainColors.secondary : BrainColors.tertiary,
            ),
          ),
        ],
      ),
    );
  }
}
