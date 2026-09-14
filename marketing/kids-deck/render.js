#!/usr/bin/env osascript -l JavaScript
// Проверочный рендер: .pptx → .pdf через Keynote → PNG постранично через PDFKit.
// Запуск: osascript -l JavaScript render.js /abs/path/deck.pptx /abs/outdir
ObjC.import("Foundation");
ObjC.import("AppKit");
ObjC.import("PDFKit");

function run(argv) {
  const pptx = argv[0];
  const outDir = argv[1];
  const pdfPath = outDir + "/deck.pdf";
  $.NSFileManager.defaultManager.createDirectoryAtPathWithIntermediateDirectoriesAttributesError($(outDir), true, $(), null);

  let step = "launch";
  try {
    const Keynote = Application("Keynote");
    Keynote.includeStandardAdditions = true;
    Keynote.activate();
    delay(1);
    step = "open";
    const doc = Keynote.open(Path(pptx));
    delay(1);
    step = "export";
    Keynote.export(doc, { to: Path(pdfPath), as: "PDF", withProperties: { imageQuality: "Better" } });
    step = "close";
    doc.close({ saving: "no" });
  } catch (e) {
    return "keynote step '" + step + "' failed: " + e;
  }

  step = "pdf";
  const url = $.NSURL.fileURLWithPath($(pdfPath));
  const pdf = $.PDFDocument.alloc.initWithURL(url);
  if (pdf.isNil()) return "pdf not readable: " + pdfPath;
  const n = pdf.pageCount;
  const out = [];
  for (let i = 0; i < n; i++) {
    const page = pdf.pageAtIndex(i);
    const img = page.thumbnailOfSizeForBox($.NSMakeSize(1600, 900), $.kPDFDisplayBoxMediaBox);
    const tiff = img.TIFFRepresentation;
    const rep = $.NSBitmapImageRep.imageRepWithData(tiff);
    const png = rep.representationUsingTypeProperties($.NSBitmapImageFileTypePNG, $.NSDictionary.dictionary);
    const p = outDir + "/slide-" + String(i + 1).padStart(2, "0") + ".png";
    png.writeToFileAtomically($(p), true);
    out.push(p);
  }
  return "pages: " + n + "\n" + out.join("\n");
}
