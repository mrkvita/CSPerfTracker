"""Suunto's activity ids and what each counts as in our app (`endurance`, `strength`, or "other").

The ids are Suunto's `SuuntoActivityType` (given by me; seen in my own export: 0, 1, 2, 4, 11, 17,
21, 23, 70, 85). Every workout is stored with its activity name, whatever it is; which activities
count is decided here, in one place, when the days are totalled (`classify`, re-applied on every
start). Add an activity to `ENDURANCE` or `STRENGTH` and it counts at once, also for workouts that
are already stored. Nothing is dropped for being of an unknown kind or for its length.
"""

from __future__ import annotations

from enum import IntEnum


class Activity(IntEnum):
    WALKING = 0
    RUNNING = 1
    CYCLING = 2
    CROSS_COUNTRY_SKIING = 3
    OTHER_1 = 4
    OTHER_2 = 5
    OTHER_3 = 6
    OTHER_4 = 7
    OTHER_5 = 8
    OTHER_6 = 9
    MOUNTAIN_BIKING = 10
    HIKING = 11
    ROLLER_SKATING = 12
    DOWNHILL_SKIING = 13
    PADDLING = 14
    ROWING = 15
    GOLF = 16
    INDOOR = 17
    PARKOUR = 18
    BALLGAMES = 19
    OUTDOOR_GYM = 20
    SWIMMING = 21
    TRAIL_RUNNING = 22
    GYM = 23
    NORDIC_WALKING = 24
    HORSEBACK_RIDING = 25
    MOTOR_SPORTS = 26
    SKATEBOARDING = 27
    WATER_SPORTS = 28
    CLIMBING = 29
    SNOWBOARDING = 30
    SKI_TOURING = 31
    FITNESS_CLASS = 32
    SOCCER = 33
    TENNIS = 34
    BASKETBALL = 35
    BADMINTON = 36
    BASEBALL = 37
    VOLLEYBALL = 38
    AMERICAN_FOOTBALL = 39
    TABLE_TENNIS = 40
    RACQUETBALL = 41
    SQUASH = 42
    FLOORBALL = 43
    HANDBALL = 44
    SOFTBALL = 45
    BOWLING = 46
    CRICKET = 47
    RUGBY = 48
    ICE_SKATING = 49
    ICE_HOCKEY = 50
    YOGA = 51
    INDOOR_CYCLING = 52
    TREADMILL = 53
    CROSSFIT = 54
    CROSSTRAINER = 55
    ROLLER_SKIING = 56
    INDOOR_ROWING = 57
    STRETCHING = 58
    TRACK_AND_FIELD = 59
    ORIENTEERING = 60
    SUP = 61
    COMBAT_SPORTS = 62
    KETTLEBELL = 63
    DANCING = 64
    SNOWSHOEING = 65
    FRISBEE_GOLF = 66
    FUTSAL = 67
    MULTISPORT = 68
    AEROBICS = 69
    TREKKING = 70
    SAILING = 71
    KAYAKING = 72
    CIRCUIT_TRAINING = 73
    TRIATHLON = 74
    PADEL = 75
    CHEERLEADING = 76
    BOXING = 77
    SCUBADIVING = 78
    FREEDIVING = 79
    ADVENTURE_RACING = 80
    GYMNASTICS = 81
    CANOEING = 82
    MOUNTAINEERING = 83
    TELEMARKSKIING = 84
    OPENWATER_SWIMMING = 85
    WINDSURFING = 86
    KITESURFING_KITING = 87
    PARAGLIDING = 88
    SNORKELING = 90
    SURFING = 91
    SWIMRUN = 92
    DUATHLON = 93
    AQUATHLON = 94
    OBSTACLE_RACING = 95
    FISHING = 96
    HUNTING = 97
    GRAVEL_CYCLING = 99
    MERMAIDING = 100
    SPEARFISHING = 101
    JUMP_ROPE = 102
    TRACK_RUNNING = 103
    CALISTHENICS = 104
    E_BIKING = 105
    E_MTB = 106
    BACKCOUNTRY_SKIING = 107
    WHEELCHAIR = 108
    HAND_CYCLING = 109
    SPLIT_BOARDING = 110
    BIATHLON = 111
    MEDITATION = 112
    FIELD_HOCKEY = 113
    CYCLOCROSS = 114
    VERTICAL_RUN = 115
    SKI_MOUNTAINEERING = 116
    SKATE_SKIING = 117
    CLASSIC_SKIING = 118
    CHORES = 119
    PILATES = 120
    NEW_YOGA = 121


# Steady cardio you do for a long time: what the "endurance" factor means. Walking and hiking count
# (my decision); team and ball sports, yoga, `OTHER_n` and the like are left out.
ENDURANCE: frozenset[Activity] = frozenset(
    {
        Activity.WALKING,
        Activity.RUNNING,
        Activity.CYCLING,
        Activity.CROSS_COUNTRY_SKIING,
        Activity.MOUNTAIN_BIKING,
        Activity.HIKING,
        Activity.ROLLER_SKATING,
        Activity.PADDLING,
        Activity.ROWING,
        Activity.SWIMMING,
        Activity.TRAIL_RUNNING,
        Activity.NORDIC_WALKING,
        Activity.INDOOR_CYCLING,
        Activity.TREADMILL,
        Activity.CROSSTRAINER,
        Activity.ROLLER_SKIING,
        Activity.INDOOR_ROWING,
        Activity.TREKKING,
        Activity.OPENWATER_SWIMMING,
        Activity.GRAVEL_CYCLING,
        Activity.TRACK_RUNNING,
        Activity.CYCLOCROSS,
        Activity.VERTICAL_RUN,
        Activity.SNOWSHOEING,
        Activity.KAYAKING,
        Activity.CANOEING,
        Activity.SWIMRUN,
        Activity.TRIATHLON,
        Activity.DUATHLON,
        Activity.AQUATHLON,
        Activity.SKATE_SKIING,
        Activity.CLASSIC_SKIING,
    }
)

# Lifting and bodyweight strength work. `INDOOR` is Suunto's generic indoor mode: I use it for
# strength sessions (my decision), so it counts as strength.
STRENGTH: frozenset[Activity] = frozenset(
    {
        Activity.GYM,
        Activity.INDOOR,
        Activity.OUTDOOR_GYM,
        Activity.CROSSFIT,
        Activity.KETTLEBELL,
        Activity.CALISTHENICS,
    }
)


def activity_label(activity_id: int) -> str:
    """The name a workout is stored with: Suunto's own ("RUNNING"), or "ACTIVITY_999" if unknown."""
    try:
        return Activity(activity_id).name
    except ValueError:
        return f"ACTIVITY_{activity_id}"


def classify(label: str) -> str:
    """`"endurance"` or `"strength"` for a stored activity name that counts, else `"other"`.

    Workouts are stored whatever their activity; this is the only place that decides which ones
    count, and it is applied again on every start (`WorkoutFacade.reclassify`).
    """
    try:
        activity = Activity[label]
    except KeyError:
        return "other"
    if activity in ENDURANCE:
        return "endurance"
    if activity in STRENGTH:
        return "strength"
    return "other"


def readable(label: str) -> str:
    """A stored activity name for people: "Other 1", "Activity 999"."""
    return label.replace("_", " ").capitalize()
