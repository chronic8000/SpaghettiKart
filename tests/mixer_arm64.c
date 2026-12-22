// Build with src/audio/mixer.c from an ARM64 MSVC developer shell (see docs/BUILDING.md).
#include "audio/mixer.h"
#include <stdio.h>
#include <string.h>

int main(void) {
    const int gains[] = { INT16_MIN, -32767, -12345, -1, 0, 1, 16384, INT16_MAX };
    const int offsets[] = { 0, 1, 7, 8, 128 };
    unsigned seed = 1;
    for (int round = 0; round < 128; ++round) {
        for (int g = 0; g < sizeof(gains) / sizeof(*gains); ++g) {
            for (int d = 0; d < sizeof(offsets) / sizeof(*offsets); ++d) {
                int16_t expected[256], result[256];
                for (int i = 0; i < 256; ++i) {
                    seed = seed * 1664525u + 1013904223u;
                    expected[i] = (int16_t)(seed >> 16);
                }
                expected[0] = INT16_MIN;
                expected[1] = INT16_MAX;
                int gain = gains[g], offset = offsets[d], count = 2 * round;
                aLoadBufferImpl(expected, 0, sizeof(expected));
                aMixImpl(gain, 0, offset * 2, count);
                aSaveBufferImpl(0, result, sizeof(result));
                int samples = (((count & ~15) + 31) & ~31) / 2;
                for (int i = 0; i < samples; ++i) {
                    int in = expected[i], out = expected[i + offset];
                    int mixed = gain == INT16_MIN ? out - in : (out * 32767 + in * gain + 16384) >> 15;
                    expected[i + offset] = mixed < INT16_MIN ? INT16_MIN : mixed > INT16_MAX ? INT16_MAX : mixed;
                }
                if (memcmp(expected, result, sizeof(result))) {
                    fprintf(stderr, "Mismatch: gain=%d offset=%d count=%d\n", gain, offset, count);
                    return 1;
                }
            }
        }
    }
    puts("5120 mixer cases matched the scalar reference");
    return 0;
}
