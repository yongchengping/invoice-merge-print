# PDF 发票合并打印助手 1.0.4 · Source downloads

下面的下载地址对应版本 1.0.4。可分别下载应用和 PDF 引擎源码。构建步骤见 [BUILD.md](https://github.com/yongchengping/invoice-merge-print/blob/c957475326fb643a2fbd9b3c4232059b22c62a6c/BUILD.md)。

Direct downloads for the application and PDF components. Follow the build instructions in BUILD.md. All checksums are SHA-256 for the downloaded archives. GitHub can change archive compression over time. Each Git revision is pinned in the download URL.

- [Application 1.0.4](https://github.com/yongchengping/invoice-merge-print/archive/c957475326fb643a2fbd9b3c4232059b22c62a6c.zip) · commit `c957475326fb643a2fbd9b3c4232059b22c62a6c`
- [PyMuPDF 1.24.11](https://files.pythonhosted.org/packages/d4/a3/3edbb6be649e311107b320141cae0353d4cc9c6593eba7691f16c53c9c71/PyMuPDF-1.24.11.tar.gz) · `6e45e57f14ac902029d4aacf07684958d0e58c769f47d9045b2048d0a3d20155`

## MuPDF 1.24.10

将主项目解压到 mupdf 文件夹。将每个子项目压缩包中的顶层目录内容放入表中给出的相对路径。也可以用下面的命令直接取得相同提交。

Extract the MuPDF source and put each submodule’s contents under the relative path shown below, omitting its wrapper directory. Alternatively, use Git to fetch the pinned revisions.

```sh
git clone --recursive --branch 1.24.10 --depth 1 https://github.com/ArtifexSoftware/mupdf.git
git -C mupdf rev-parse HEAD
```

| Directory | Download | SHA-256 |
| --- | --- | --- |
| `mupdf` | [mupdf](https://codeload.github.com/ArtifexSoftware/mupdf/tar.gz/63f5b58b131fb33ac928e0e20d03472a266fee1d) | `6f4facd79e491473d5d0f48f7747b7ce60d9908b29c65d4f133904aa681e5382` |
| `thirdparty/curl` | [thirdparty-curl](https://codeload.github.com/ArtifexSoftware/thirdparty-curl/tar.gz/f43c6fbb2dbdf68dfdd0f0c3399e3711a621614a) | `191d643906d98856f48e7523a2bc7579d308510f2aa46d573b97ef5f7c6ec5c6` |
| `thirdparty/extract` | [extract](https://codeload.github.com/ArtifexSoftware/extract/tar.gz/ed5acb1397fc48f7e11804e9a72e37dd25a05c93) | `96074038ca5c7b1c704691bbd875ef6299940a9c3ab010541f321d4302d06114` |
| `thirdparty/freeglut` | [thirdparty-freeglut](https://codeload.github.com/ArtifexSoftware/thirdparty-freeglut/tar.gz/13ae6aa2c2f9a7b4266fc2e6116c876237f40477) | `afef0ab31a56d45752639d8c32618cc6dc316c2d3aaecf4a67bb97c7b48aa227` |
| `thirdparty/freetype` | [thirdparty-freetype2](https://codeload.github.com/ArtifexSoftware/thirdparty-freetype2/tar.gz/de8b92dd7ec634e9e2b25ef534c54a3537555c11) | `b415f8e16d7e95e9b7f6130b6e437a6cdf6cd60283c504595cd29ba94ac491a6` |
| `thirdparty/gumbo-parser` | [thirdparty-gumbo-parser](https://codeload.github.com/ArtifexSoftware/thirdparty-gumbo-parser/tar.gz/289f3de61d9fc6a9812a6900c23e74c4d1fbde7d) | `158de97d9574dfda16745d94d2e795e8e96c01373055b6c788c44fccc4b199d4` |
| `thirdparty/harfbuzz` | [thirdparty-harfbuzz](https://codeload.github.com/ArtifexSoftware/thirdparty-harfbuzz/tar.gz/07c4f02f8c39f4227887249afbd193859da34a68) | `ddbbe3a3479a7ee3f79fc42d1b1752b064b2181f0c17dbec679da3f352293fae` |
| `thirdparty/jbig2dec` | [jbig2dec](https://codeload.github.com/ArtifexSoftware/jbig2dec/tar.gz/1d1347e38a55e657dcc4c8f1c77bb3a26bfc9ff3) | `be474d40115981fb4f598efc61e567c31bb5e6b0dec4b03c9cc09c699c728c7c` |
| `thirdparty/lcms2` | [thirdparty-lcms2](https://codeload.github.com/ArtifexSoftware/thirdparty-lcms2/tar.gz/ab4547bd04a13590a6e72833f9928fc1c31da12e) | `8ff6a427e9862518fb0e297fc6e99eff56b0df0b3c87dfbc12f49384fda99926` |
| `thirdparty/leptonica` | [thirdparty-leptonica](https://codeload.github.com/ArtifexSoftware/thirdparty-leptonica/tar.gz/d2ed8c535bbc423f39f2b2d4c024d561405a46ef) | `98e2b3f9b30357118ee04cfb692a32b2bf1659377c5b1dd11ddcbe414417dbd6` |
| `thirdparty/libjpeg` | [thirdparty-libjpeg](https://codeload.github.com/ArtifexSoftware/thirdparty-libjpeg/tar.gz/86a6eb695a6af7814f4b111aae0bdb5a20cbc344) | `98417a8f8b25d3d726fc2da85b7abc9e929da7835716ef7c58ae9ee91a478bfd` |
| `thirdparty/mujs` | [mujs](https://codeload.github.com/ArtifexSoftware/mujs/tar.gz/57e3f01d5f29c5823be725d96284488edf5f8ae1) | `34d6c384b6620fc5952e972ad8f0f964afe7dd05cc0862945f04defc5e3d32d4` |
| `thirdparty/openjpeg` | [thirdparty-openjpeg](https://codeload.github.com/ArtifexSoftware/thirdparty-openjpeg/tar.gz/7bd802666d6b8a1b5c9d947c5bd926fae2927b38) | `80c80b8b8c0b48363548d1336cd0e0dc0ca20dc2dc82f6fc68506656cc3a9b49` |
| `thirdparty/tesseract` | [thirdparty-tesseract](https://codeload.github.com/ArtifexSoftware/thirdparty-tesseract/tar.gz/bff8be466e9c26890c57106ffe57e8e5959690f3) | `109aefd8c7ae6035fca208946167339a3c0d0ed22f64886097d00951a26a0372` |
| `thirdparty/zlib` | [thirdparty-zlib](https://codeload.github.com/ArtifexSoftware/thirdparty-zlib/tar.gz/04f42ceca40f73e2978b50e93806c2a18c1281fc) | `4222246756ce25f9a39eb749a83f160fdd01973de70b75f40dc60f544f327dfe` |

See [the upstream revision list](vendor/artifex/mupdf-revisions.json) and [third-party notices](THIRD_PARTY.md).
