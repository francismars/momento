# How Momento became a desktop recorder

The earliest preserved snapshot is a browser journal with a Node server and speech helper. The project moved to Python and Qt to capture selected application audio and windows directly. The earlier desktop snapshot contains the first preserved recording, screenshot, reminder and review modules. Its original flat layout is preserved for historical reference.

The first versioned desktop baseline is 0.6.0. It brings the audio, screen and notes timeline together with local transcription, speaker estimates and search. Git history starts at import. Earlier dates and intermediate commits have not been reconstructed.

| Local archive branch | Entries | Original ZIP SHA-256 |
| --- | ---: | --- |
| archive/journal | 8 | `2f721791e74ea15ad0ebb9d3cc4ed1b66d99ccba3a02674a31599ca8209cc0de` |
| archive/desktop | 28 | `3ef433386408e94c5321992790a636155c7f6e00808916bcfcd7156a54b266c0` |

Both archives passed CRC checks. Every stored Git blob was compared byte for byte with the corresponding ZIP member. The local branches are independent roots and are excluded from the public distribution.
