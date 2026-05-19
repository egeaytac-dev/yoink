Kompakt Video İndirici — Başlangıç

Özet
- Python + yt-dlp + ffmpeg + PySide6 ile Windows için minimal uygulama.

Kurulum (Windows)
1. Python 3.11 yükleyin.
2. ffmpeg indirin ve PATH'e ekleyin: https://ffmpeg.org/download.html
3. Çalışma dizininde:

```powershell
python -m pip install -r requirements.txt
```

Çalıştırma
```powershell
python -m src.main
```

Notlar
- Bu ilk sürüm prototipidir: `yt-dlp` ve `ffmpeg` sisteminizde olmalıdır.
- Hızlandırma için GPU destekli ffmpeg build önerilir.

Paketleme (Windows)

PyInstaller kullanarak tek bir `exe` oluşturabilirsiniz:

```powershell
# Gereksinimleri yükleyin
python -m pip install pyinstaller

# Ardından build script'i çalıştırın
.
\packaging\build.ps1
```

Not: `ffmpeg` ikilisini uygulamaya gömmek yerine yükleyici tarafından PATH'e eklemeyi tercih edin; bazı codec'ler lisans/kısıtlamalara tabidir.
