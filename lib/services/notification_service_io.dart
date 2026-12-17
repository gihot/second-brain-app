/// Native iOS/Android/macOS local notification service.
///
/// Schedules reminder notes directly on the device via
/// `flutter_local_notifications` — 100% free, offline-capable, and works on
/// iPhone sideloading (AltStore/SideStore) without an Apple Developer APNs key.
library;

import 'dart:io' show Platform;

import 'package:flutter/foundation.dart';
import 'package:flutter_local_notifications/flutter_local_notifications.dart';
import 'package:timezone/data/latest_all.dart' as tz_data;
import 'package:timezone/timezone.dart' as tz;

import '../models/note_model.dart';
import 'cache_service.dart';

class NotificationService {
  static final NotificationService instance = NotificationService._();
  NotificationService._();

  final FlutterLocalNotificationsPlugin _plugin =
      FlutterLocalNotificationsPlugin();
  bool _initialized = false;
  bool _granted = false;

  bool get _isMobilePlatform {
    if (kIsWeb) return false;
    try {
      return Platform.isIOS || Platform.isAndroid || Platform.isMacOS;
    } catch (_) {
      return false;
    }
  }

  String get permissionState => _granted ? 'granted' : 'default';
  bool get isGranted => _granted;
  bool get isSupported => _isMobilePlatform;

  bool get notificationsEnabled =>
      _isMobilePlatform && CacheService.instance.notificationsEnabled;

  void setEnabled(bool value) =>
      CacheService.instance.setNotificationsEnabled(value);

  Future<void> _ensureInitialized() async {
    if (_initialized || !_isMobilePlatform) return;
    tz_data.initializeTimeZones();
    const darwin = DarwinInitializationSettings(
      requestAlertPermission: false,
      requestBadgePermission: false,
      requestSoundPermission: false,
    );
    const android = AndroidInitializationSettings('@mipmap/ic_launcher');
    const settings = InitializationSettings(
      iOS: darwin,
      macOS: darwin,
      android: android,
    );
    await _plugin.initialize(settings: settings);
    _initialized = true;
  }

  Future<bool> requestPermission() async {
    if (!_isMobilePlatform) return false;
    try {
      await _ensureInitialized();
      if (Platform.isIOS) {
        final ios = _plugin.resolvePlatformSpecificImplementation<
            IOSFlutterLocalNotificationsPlugin>();
        _granted = (await ios?.requestPermissions(
              alert: true,
              badge: true,
              sound: true,
            )) ??
            false;
      } else if (Platform.isMacOS) {
        final mac = _plugin.resolvePlatformSpecificImplementation<
            MacOSFlutterLocalNotificationsPlugin>();
        _granted = (await mac?.requestPermissions(
              alert: true,
              badge: true,
              sound: true,
            )) ??
            false;
      } else {
        _granted = true;
      }
      return _granted;
    } catch (_) {
      return false;
    }
  }

  Future<({bool ok, String? error})> enablePush() async {
    if (!_isMobilePlatform) {
      return (ok: false, error: 'Nur auf iOS / Mobilgeräten verfügbar.');
    }
    final ok = await requestPermission();
    if (!ok) {
      return (ok: false, error: 'Benachrichtigungen wurden nicht erlaubt.');
    }
    setEnabled(true);
    await syncReminders(CacheService.instance.getAllNotes());
    return (ok: true, error: null);
  }

  Future<void> disablePush() async {
    if (!_isMobilePlatform) return;
    setEnabled(false);
    try {
      await _ensureInitialized();
      await _plugin.cancelAll();
    } catch (_) {}
  }

  Future<int> sendTest() async => 0;

  Future<void> refreshSubscription() async {
    if (!notificationsEnabled) return;
    await syncReminders(CacheService.instance.getAllNotes());
  }

  /// Reconciles all future reminder notes with OS-scheduled local alerts.
  Future<void> syncReminders(List<Note> notes) async {
    if (!notificationsEnabled) return;
    try {
      await _ensureInitialized();
      await _plugin.cancelAll();
      final nowUtc = DateTime.now().toUtc();
      const details = NotificationDetails(
        iOS: DarwinNotificationDetails(
          presentAlert: true,
          presentSound: true,
          presentBadge: true,
        ),
        android: AndroidNotificationDetails(
          'second_brain_reminders',
          'Erinnerungen',
          importance: Importance.high,
          priority: Priority.high,
        ),
      );

      for (final note in notes) {
        if (note.thoughtType != ThoughtType.reminder) continue;
        if (note.status == NoteStatus.archived ||
            note.para == ParaCategory.archive) {
          continue;
        }
        final raw = note.remindAt;
        if (raw == null || raw.isEmpty) continue;
        final dt = DateTime.tryParse(raw)?.toUtc();
        if (dt == null || !dt.isAfter(nowUtc)) continue;

        final scheduled = tz.TZDateTime.from(dt, tz.UTC);
        final notifId = note.id.hashCode & 0x7fffffff;
        await _plugin.zonedSchedule(
          id: notifId,
          title: note.title,
          body: note.excerpt.isNotEmpty ? note.excerpt : 'Erinnerung aus deinem Second Brain',
          scheduledDate: scheduled,
          notificationDetails: details,
          androidScheduleMode: AndroidScheduleMode.inexactAllowWhileIdle,
          payload: note.id,
        );
      }
    } catch (_) {
      // Never break app flow if OS scheduling fails.
    }
  }
}
