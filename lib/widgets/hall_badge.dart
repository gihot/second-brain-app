import 'package:flutter/material.dart';
import '../models/note_model.dart';
import '../theme/brain_colors.dart';

Color hallColor(MemoryHall hall) {
  switch (hall) {
    case MemoryHall.fact:
      return BrainColors.hallFact;
    case MemoryHall.event:
      return BrainColors.hallEvent;
    case MemoryHall.discovery:
      return BrainColors.hallDiscovery;
    case MemoryHall.preference:
      return BrainColors.hallPreference;
    case MemoryHall.advice:
      return BrainColors.hallAdvice;
    case MemoryHall.unclassified:
      return BrainColors.hallUnclassified;
  }
}

String hallLabel(MemoryHall hall) {
  switch (hall) {
    case MemoryHall.fact:        return 'Fakt';
    case MemoryHall.event:       return 'Ereignis';
    case MemoryHall.discovery:   return 'Entdeckung';
    case MemoryHall.preference:  return 'Präferenz';
    case MemoryHall.advice:      return 'Rat';
    case MemoryHall.unclassified: return 'Unsortiert';
  }
}
