Windows packaging (offline, include JS runtime)

Hedef: Uygulama Windows için paketlenirken `deno.exe` (veya tercihinize göre `node.exe`) uygulama içinde gömülü gelsin. Uygulama çalışma zamanı içinde ekstra internet indirmesi yapmayacak.

Adımlar

- 1) Temel fikir
  - Paket içine `vendor/deno/bin/deno.exe` dosyasını ekleyin. Uygulama başlatıldığında `src/backend/ytdlp_wrapper.py` Windows'ta vendor içindeki `deno.exe`'yi tercih edecek.

- 2) `deno.exe` dosyasını ekleme
  - Dosyayı resmi kaynaktan manuel indirin (bu adımı otomatikleştirmiyoruz; projenize dahil ederken indirilen ikiliyi doğrulayın).
  - Kök dizin içinde `vendor\deno\bin\deno.exe` yoluna kopyalayın.
  - Alternatif olarak, projede bulunan `scripts\embed_vendor_deno.ps1` betiğini kullanarak yerel bir `deno.exe` dosyasını paket içine kopyalayabilirsiniz:

```
# PowerShell (projede çalıştırılmalıdır)
.
\scripts\embed_vendor_deno.ps1 C:\path\to\deno.exe
```

- 3) Checksum ve doğrulama
  - `embed_vendor_deno.ps1` otomatik olarak SHA256 hesaplayıp `vendor\deno\deno.exe.sha256` dosyasına yazar.

- 4) PyInstaller / Paketleme
  - PyInstaller kullanıyorsanız `--add-binary` ile ekleyin:

```
pyinstaller --onefile --add-binary "vendor/deno/bin/deno.exe;vendor/deno/bin" your_app.spec
```

  - Veya spec dosyanıza `binaries=[('vendor/deno/bin/deno.exe', 'vendor/deno/bin')]` ekleyin.

- 4b) Hazır build script (önerilen)
  - Repo içinde `scripts\build_windows_onefile.ps1` ekledim. Bu script PyInstaller'i `.venv` içindeki `python` ile çağırır, varsa `vendor/deno/bin/deno.exe`, `vendor/node/bin/node.exe` ve `vendor/ffmpeg/bin/ffmpeg.exe` ikililerini otomatik tespit edip `--add-binary` ile ekler.
  - Kullanım (projede çalıştırın):

```
powershell -ExecutionPolicy Bypass -File .\scripts\build_windows_onefile.ps1
```

  - Script parametreleri: `-EntryPoint` (varsayılan: `src/main.py`), `-Name` (exe adı), `-NoConsole`, `-Clean`.

- 5) Dağıtım
  - Oluşan installer/zip içinde `vendor/deno/bin/deno.exe` bulunduğundan emin olun. Kullanıcılar uygulamayı çalıştırdıklarında ek indirme/kurulum yapmadan çalışmalıdır.

Notlar
- Bu repo Windows-only gömülü runtime yaklaşımını destekler: `src/backend/ytdlp_wrapper.py` Windows'ta vendor içindekini tercih edecek şekilde güncellendi.
- Benzer şekilde `vendor/ffmpeg/bin` içine ffmpeg (.exe) koyup `find_ffmpeg()` ile birlikte kullanabilirsiniz.
