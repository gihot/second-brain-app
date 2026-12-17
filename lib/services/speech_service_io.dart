import 'dart:io' show Platform;

import 'package:flutter/foundation.dart';
import 'package:speech_to_text/speech_to_text.dart';

/// Native iOS/Android/macOS SpeechService backed by Apple SFSpeechRecognizer
/// (via `speech_to_text`). Safe no-op in headless VM tests.
class SpeechService {
  static bool get isSupported {
    if (kIsWeb) return false;
    try {
      return Platform.isIOS || Platform.isAndroid || Platform.isMacOS;
    } catch (_) {
      return false;
    }
  }

  final SpeechToText _stt = SpeechToText();
  bool _initialized = false;
  bool _listening = false;

  bool get isListening => _listening;

  Future<void> startListening({
    required void Function(String transcript) onResult,
    required void Function() onEnd,
    String lang = 'de-DE',
  }) async {
    if (!isSupported) return;
    var ended = false;
    void finishOnce() {
      if (ended) return;
      ended = true;
      _listening = false;
      onEnd();
    }

    try {
      if (!_initialized) {
        _initialized = await _stt.initialize(
          onStatus: (status) {
            if (status == 'done' || status == 'notListening') {
              finishOnce();
            }
          },
          onError: (_) => finishOnce(),
        );
      }
      if (!_initialized) {
        finishOnce();
        return;
      }

      _listening = true;
      final localeId = lang.replaceAll('-', '_');
      await _stt.listen(
        localeId: localeId,
        listenOptions: SpeechListenOptions(
          listenMode: ListenMode.dictation,
          partialResults: false,
          cancelOnError: true,
        ),
        onResult: (result) {
          if (result.finalResult && result.recognizedWords.trim().isNotEmpty) {
            onResult(result.recognizedWords.trim());
          }
        },
      );
    } catch (_) {
      finishOnce();
    }
  }

  void stopListening() {
    if (!_listening) return;
    _listening = false;
    try {
      _stt.stop();
    } catch (_) {}
  }

  void dispose() {
    stopListening();
    try {
      _stt.cancel();
    } catch (_) {}
  }
}
