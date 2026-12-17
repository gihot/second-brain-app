import 'dart:io';
import 'dart:typed_data';

import 'package:path_provider/path_provider.dart';
import 'package:share_plus/share_plus.dart';

/// Writes the ZIP archive to a temp file and opens the native iOS/Android
/// Share Sheet so the user can save it to Files / iCloud Drive / AirDrop.
Future<void> triggerZipDownload(Uint8List bytes, String fileName) async {
  try {
    if (!Platform.isIOS && !Platform.isAndroid && !Platform.isMacOS) return;
    final dir = await getTemporaryDirectory();
    final file = File('${dir.path}/$fileName');
    await file.writeAsBytes(bytes, flush: true);
    await SharePlus.instance.share(
      ShareParams(
        files: [XFile(file.path, name: fileName, mimeType: 'application/zip')],
        subject: 'Second Brain Backup',
      ),
    );
  } catch (_) {}
}
