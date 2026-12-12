"""Frozen Chronos Rev-B ring figures (read-only use), in nanoseconds of a node's local clock.
Movement 1,542 Hz; 32 movements per revolution (48.1875 Hz); 8 movements = one transaction corner = 90 degrees.
Human Gate ruling (W1): the fixed 90-degree I/Q reference is the inter-node reference. Node A runs the I phase, node B
the Q phase, exactly one quarter turn (8 movements) later. Drift thresholds: +-1 movement warn/correct, +-2 movements
suspend fail-closed."""
from fractions import Fraction

MOVEMENT_HZ = 1542
MOVEMENTS_PER_REVOLUTION = 32
MOVEMENT_NS = float(Fraction(10 ** 9, MOVEMENT_HZ))           # 648,508.43 ns
REVOLUTION_NS = float(Fraction(32 * 10 ** 9, MOVEMENT_HZ))     # 20,752,269.78 ns (48.1875 Hz)
QUARTER_NS = float(Fraction(8 * 10 ** 9, MOVEMENT_HZ))         # 5,188,067.44 ns: the 90-degree I/Q reference
WARN_NS = 1 * MOVEMENT_NS     # Human Gate ruling
SUSPEND_NS = 2 * MOVEMENT_NS  # Human Gate ruling


def wrap(x, period=REVOLUTION_NS):
    """Wrap a phase difference into (-period/2, period/2]."""
    y = (x + period / 2) % period - period / 2
    return y if y != -period / 2 else period / 2
