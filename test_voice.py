import pyaudio
import vosk
import json
import sys

MODEL_PATH = "vosk-model-small-ru-0.22"

def main():
    print("=== ТЕСТ ГОЛОСОВОГО РАСПОЗНАВАНИЯ (PyAudio) ===")
    print("Загрузка модели Vosk...")
    try:
        model = vosk.Model(MODEL_PATH)
    except Exception as e:
        print(f"\n[ОШИБКА] Не удалось загрузить модель. Проверь, что папка '{MODEL_PATH}' лежит рядом со скриптом.")
        print(f"Подробности: {e}")
        return

    # Инициализируем распознаватель (16000 Гц - стандартная частота для Vosk)
    rec = vosk.KaldiRecognizer(model, 16000)

    # Инициализируем PyAudio
    p = pyaudio.PyAudio()
    
    try:
        # Открываем поток с микрофона
        stream = p.open(format=pyaudio.paInt16,
                        channels=1,
                        rate=16000,
                        input=True,
                        frames_per_buffer=8000)
        
        print("\nМикрофон открыт! Говори что-нибудь в микрофон...")
        print("Для выхода нажми Ctrl+C\n")

        while True:
            # Читаем данные из микрофона
            data = stream.read(4000, exception_on_overflow=False)
            
            # Отправляем в Vosk
            if rec.AcceptWaveform(data):
                result = json.loads(rec.Result())
                text = result.get("text", "")
                if text:
                    print(f"РАСПОЗНАНО: {text}")
            else:
                # Промежуточный результат (чтобы видеть, что процесс идет)
                partial = json.loads(rec.PartialResult())
                part_text = partial.get("partial", "")
                if part_text:
                    print(f"... {part_text}", end="\r")

    except KeyboardInterrupt:
        print("\n\nТест завершен.")
    except Exception as e:
        print(f"\n[ОШИБКА] Проблема с микрофоном: {e}")
    finally:
        # Корректно закрываем потоки при выходе
        if 'stream' in locals():
            stream.stop_stream()
            stream.close()
        p.terminate()

if __name__ == "__main__":
    main()