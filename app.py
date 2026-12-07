import os, glob, json, time, asyncio, subprocess, threading, urllib.parse
from datetime import datetime
import requests
import edge_tts
from google import genai
from flask import Flask, render_template
from flask_socketio import SocketIO
from apscheduler.schedulers.background import BackgroundScheduler

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")
SUARA_NARATOR = "id-ID-ArdiNeural"

# Jadwal Prime Time Indonesia:
# 04:55 UTC = 11:55 WIB (Sampai di Telegram HP tepat 12:00 WIB)
# 10:55 UTC = 17:55 WIB (Sampai di Telegram HP tepat 18:00 WIB)
# 13:55 UTC = 20:55 WIB (Sampai di Telegram HP tepat 21:00 WIB)
JADWAL_UTC_JAM = "4,10,13"
JADWAL_UTC_MENIT = 55

app = Flask(__name__)
socketio = SocketIO(app, cors_allowed_origins="*")
sedang_bekerja = False

def lapor_kantor(agent_id, nama, pesan):
    print(f"[{nama}] {pesan}", flush=True)
    socketio.emit('update_status', {'agent_id': agent_id, 'nama': nama, 'pesan': pesan})
    time.sleep(1.2)

def bersihkan_file_lama():
    for folder in ["assets/*", "output/*"]:
        for f in glob.glob(folder):
            try:
                os.remove(f)
            except Exception:
                pass

async def buat_suara_tts(teks, file_output):
    communicate = edge_tts.Communicate(teks, SUARA_NARATOR)
    await communicate.save(file_output)

def dapatkan_durasi(file_audio):
    cmd = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", file_audio]
    return float(subprocess.check_output(cmd).decode().strip())

def unduh_gambar_dengan_retry(url, path_simpan, maks_coba=3):
    for _ in range(maks_coba):
        try:
            res = requests.get(url, timeout=60)
            if res.status_code == 200 and len(res.content) > 1000:
                with open(path_simpan, "wb") as f:
                    f.write(res.content)
                return True
        except Exception:
            time.sleep(3)
    return False

def kirim_ke_telegram(video_path, data_cerita):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        lapor_kantor(4, "Kurir Telegram", "Token/Chat ID Telegram belum diisi!")
        return
    try:
        lapor_kantor(4, "Kurir Telegram", "Mengirim video & caption ke Telegram HP...")
        url_video = f"https://telegram.org{TELEGRAM_BOT_TOKEN}/sendVideo"

        teks_pesan = (
            f"🎬 *VIDEO ANIMASI 2D SIAP UPLOAD!*\n\n"
            f"📌 *JUDUL (YouTube Shorts):*\n`{data_cerita['judul']} #Shorts`\n\n"
            f"📝 *CAPTION (TikTok / Reels):*\n`{data_cerita['caption']}`\n\n"
            f"🏷️ *TAGAR:*\n`{data_cerita['tagar']}`"
        )

        with open(video_path, "rb") as vid:
            files = {"video": vid}
            payload = {
                "chat_id": TELEGRAM_CHAT_ID,
                "caption": teks_pesan,
                "parse_mode": "Markdown",
                "supports_streaming": True
            }
            res = requests.post(url_video, data=payload, files=files, timeout=120).json()

        if res.get("ok"):
            lapor_kantor(4, "Kurir Telegram", "Sukses terkirim ke Telegram HP kamu!")
        else:
            lapor_kantor(4, "Kurir Telegram", f"Gagal Telegram: {res.get('description', '')[:40]}")
    except Exception as e:
        lapor_kantor(4, "Kurir Telegram", f"Error kirim: {str(e)[:40]}")

def jalankan_pipeline_produksi():
    global sedang_bekerja
    if sedang_bekerja or not GEMINI_API_KEY:
        return
    sedang_bekerja = True
    bersihkan_file_lama()

    try:
        client = genai.Client(api_key=GEMINI_API_KEY)
        lapor_kantor(0, "Bos / Ide", "Meriset ide cerita animasi 2D viral...")
        prompt_gemini = """
        Buatkan konsep cerita pendek untuk video animasi 2D vertikal TikTok & YouTube Shorts (durasi sekitar 30 detik) tentang fakta psikologi manusia, kisah inspiratif, atau fabel hewan bermakna yang unik.
        Balas HANYA dalam format JSON valid tanpa markdown:
        {
          "judul": "Judul menarik memancing klik maksimal 75 karakter",
          "caption": "Caption storytelling singkat yang memancing komentar penonton di TikTok",
          "tagar": "#animasi2d #faktaunik #ceritapendek #psikologi #fyp #edukasi",
          "scenes": [
            {"narasi": "Narasi bahasa Indonesia adegan 1.", "prompt_gambar": "2D flat vector cartoon animation style, cute character thinking, vibrant colors, vertical 9:16"},
            {"narasi": "Narasi bahasa Indonesia adegan 2.", "prompt_gambar": "2D flat vector cartoon animation style, character discovering clue, expressive face, vertical 9:16"},
            {"narasi": "Narasi bahasa Indonesia adegan 3.", "prompt_gambar": "2D flat vector cartoon animation style, dramatic revelation moment, vibrant lighting, vertical 9:16"},
            {"narasi": "Narasi bahasa Indonesia adegan 4.", "prompt_gambar": "2D flat vector cartoon animation style, happy inspiring ending, warm colors, vertical 9:16"}
          ]
        }
        """
        response = client.models.generate_content(model="gemini-2.5-flash", contents=prompt_gemini)
        teks_bersih = response.text.replace("```json", "").replace("```", "").strip()
        data_cerita = json.loads(teks_bersih)
        lapor_kantor(0, "Bos / Ide", f"Naskah jadi: {data_cerita['judul'][:28]}...")

        klip_list = []
        for idx, scene in enumerate(data_cerita["scenes"]):
            lapor_kantor(1, "Illustrator 2D", f"Menggambar scene animasi 2D ke-{idx+1}...")
            prompt_encoded = urllib.parse.quote(scene["prompt_gambar"])
            url_gambar = f"https://pollinations.ai{prompt_encoded}?width=720&height=1280&model=flux&nologo=true&seed={int(time.time())+idx}"
            path_img = f"assets/scene_{idx}.jpg"
            if not unduh_gambar_dengan_retry(url_gambar, path_img):
                raise Exception(f"Gagal unduh gambar scene {idx+1}")

            lapor_kantor(2, "Voice Actor", f"Merekam suara narator scene ke-{idx+1}...")
            path_audio = f"assets/audio_{idx}.mp3"
            asyncio.run(buat_suara_tts(scene["narasi"], path_audio))
            durasi = dapatkan_durasi(path_audio) + 0.3

            lapor_kantor(3, "Editor Video", f"Menganimasikan & merender scene ke-{idx+1}...")
            path_klip = f"assets/klip_{idx}.mp4"
            total_frame = int(durasi * 25)
            filter_animasi = f"scale=1440:2560,zoompan=z='min(zoom+0.0015,1.25)':d={total_frame}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=720x1280:fps=25"
            cmd_klip = [
                "ffmpeg", "-y", "-loop", "1", "-i", path_img, "-i", path_audio,
                "-vf", filter_animasi, "-c:v", "libx264", "-preset", "ultrafast",
                "-c:a", "aac", "-shortest", "-pix_fmt", "yuv420p", path_klip
            ]
            subprocess.run(cmd_klip, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            klip_list.append(path_klip)

        lapor_kantor(3, "Editor Video", "Menggabungkan semua adegan...")
        with open("assets/daftar.txt", "w") as f:
            for k in klip_list:
                f.write(f"file '{os.path.abspath(k)}'\n")

        nama_file_final = f"output/video_{datetime.now().strftime('%Y%m%d_%H%M%S')}.mp4"
        subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "assets/daftar.txt", "-c", "copy", nama_file_final], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        # KIRIM HASIL LENGKAP KE TELEGRAM HP
        kirim_ke_telegram(nama_file_final, data_cerita)

        bersihkan_file_lama()
        lapor_kantor(4, "Kurir Telegram", "Selesai & bersih! Siap untuk jadwal berikutnya.")

    except Exception as e:
        lapor_kantor(0, "Sistem Info", f"Kendala: {str(e)[:50]}")
        bersihkan_file_lama()
    finally:
        sedang_bekerja = False

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/jalankan_manual')
def jalankan_manual():
    threading.Thread(target=jalankan_pipeline_produksi).start()
    return {"status": "dimulai"}

if __name__ == '__main__':
    scheduler = BackgroundScheduler()
    scheduler.add_job(jalankan_pipeline_produksi, 'cron', hour=JADWAL_UTC_JAM, minute=JADWAL_UTC_MENIT)
    scheduler.start()
    socketio.run(app, host='0.0.0.0', port=7860, allow_unsafe_werkzeug=True)
