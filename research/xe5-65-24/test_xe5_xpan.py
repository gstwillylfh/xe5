import struct
import unittest
import zlib
from hashlib import sha256

import xe5_xpan as xpan


class Xe5XpanTests(unittest.TestCase):
    def stock_image(self) -> bytearray:
        end = max(edit.address for edit in xpan.EDITS) + 4
        image = bytearray(end - xpan.STREAM_BASE)
        for edit in xpan.EDITS:
            struct.pack_into("<I", image, edit.address - xpan.STREAM_BASE, edit.old)
        return image

    def test_patch_has_only_the_checked_data_edits(self) -> None:
        patch = xpan.build_patch(bytes(self.stock_image()), check_stream=False)
        edits = xpan.decode_patch(patch)

        self.assertEqual(len(edits), 13)
        self.assertEqual(
            [(edit.address, edit.old, edit.new) for edit in edits],
            [(edit.address, edit.old, edit.new) for edit in xpan.EDITS],
        )
        self.assertEqual(len(patch), 172)

    def test_patch_crc_uses_the_loader_record_format(self) -> None:
        patch = xpan.build_patch(bytes(self.stock_image()), check_stream=False)
        magic, count, checksum, status = struct.unpack_from("<4sIII", patch)

        self.assertEqual(magic, b"FMPL")
        self.assertEqual(count, 13)
        self.assertEqual(checksum, zlib.crc32(patch[16:]))
        self.assertEqual(status, 0)

    def test_wrong_firmware_word_refuses_the_patch(self) -> None:
        stream = self.stock_image()
        first = xpan.EDITS[0]
        struct.pack_into("<I", stream, first.address - xpan.STREAM_BASE, 2)

        with self.assertRaisesRegex(ValueError, "expected stock 0x00000000"):
            xpan.build_patch(bytes(stream), check_stream=False)

    def test_patch_dimensions_round_65_to_24_to_eight_pixels(self) -> None:
        dimensions = {edit.name: edit.new for edit in xpan.DIMENSION_EDITS}

        for width, height in (
            ("L width", "L height"),
            ("M width", "M height"),
            ("S width", "S height"),
        ):
            self.assertEqual(dimensions[height] % 8, 0)
            exact = dimensions[width] * 24 / 65
            self.assertLess(abs(dimensions[height] - exact), 4)

    def test_catalog_hash_is_pinned(self) -> None:
        self.assertEqual(
            xpan.STREAM_SHA256,
            "eb627807dbca12cb156a5cbcb049277e1a93632f120a930a6a549a5ba7e331e2",
        )

    def test_loader_matches_the_bundled_xe5_binding_contract(self) -> None:
        loader = xpan.build_loader()
        branch = struct.unpack_from("<I", loader)[0]

        self.assertEqual(len(loader), 228792)
        self.assertEqual(branch >> 26, 5)
        self.assertTrue(all(byte == 0 for byte in loader[4:0x31000]))
        self.assertEqual(
            sha256(loader).hexdigest(),
            "a7759ba3fad05fc199986dcfa32c4867656f77851058d7762969d192637da6ac",
        )


if __name__ == "__main__":
    unittest.main()
