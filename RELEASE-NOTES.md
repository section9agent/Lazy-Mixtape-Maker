# Lazy Mixtape Maker 6.5

## Import shaders from ZIPs and files
- A new **Import ZIP / files…** button in the Shader library (or just drop files on it) adds shaders straight from files, many at once.
- **ZIPs from Shadertoy**: the ZIP the Shadertoy browser extension's **Export ZIP** button downloads (the shader's JSON and a readme) goes straight in, all its passes included, named after the shader, with its author and a link back.
- **Any ZIP of shaders**: every Shadertoy `.json`, `.milk` preset and `.glsl` file inside is added, and the **textures and video clips in the ZIP** are kept with the shaders that use them. Readmes and other extras are skipped.
- **Shadertoy JSON** files, including a whole profile in one file (every shader in it is added, not just the first), plus `.milk` and `.glsl` / `.frag` files.
- A shader you already have isn't added twice; anything that can't be used is listed, and the rest still comes in.

## Downloads
- **Windows, macOS, Linux:** the standard app.
- **-Stems** versions: the same, plus the stem engine (stem transitions, Mashup Studio, deep analysis) built in.
