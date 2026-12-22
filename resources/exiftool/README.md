# ExifTool 13.66 (vendored)

Used only for metadata that ExifRead cannot parse, notably Canon CR3
(ISO BMFF). FrameFlow invokes the executable read-only with:

```text
ExifTool.exe -j -n -EXIF:all -GPS:all -XMP:all -charset filename=UTF8 <file>
```

Source: https://exiftool.org/ (Windows 64-bit package, version 13.66).
License: see `exiftool_files/LICENSE`. ExifTool is free software; this
vendor copy is kept separate from FrameFlow source and is invoked as an
external process. It is not used to write metadata.

The bundled copy has documentation, config/fmt/arg helper files and the
optional geolocation database removed to reduce size. It has been tested
with Nikon NEF, Sony ARW and Canon CR3 files on Windows 11.
