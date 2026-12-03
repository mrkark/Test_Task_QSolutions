#!/usr/bin/env bash
set -e
cd "$(dirname "$0")/.."

if ! command -v python3 &> /dev/null; then
    echo "[ERROR] python3 could not be found."
    exit 1
fi

if [ "$#" -gt 0 ]; then
    python3 python/delete_videos.py "$@"
    exit 0
fi

echo "======================================================================"
echo "  QSolutions: Удаление видео компаний из PostgreSQL (таблица videos)"
echo "======================================================================"
echo " [1] Показать список всех видео в БД (--list)"
echo " [2] Частичное удаление: по названию компании (--company)"
echo " [3] Частичное удаление: по шаблону названия (--pattern)"
echo " [4] Частичное удаление: только zoomed-версии (--only-processed)"
echo " [5] Полное удаление ВСЕХ видео из БД (--all)"
echo " [0] Выход"
echo "======================================================================"
read -r -p "Выберите действие [0-5]: " choice

case "$choice" in
    1)
        python3 python/delete_videos.py --list
        ;;
    2)
        read -r -p "Введите точное название компании: " comp
        read -r -p "Удалить также файлы с диска? (y/N): " delfiles
        if [[ "$delfiles" =~ ^[Yy]$ ]]; then
            python3 python/delete_videos.py --company "$comp" --delete-files
        else
            python3 python/delete_videos.py --company "$comp"
        fi
        ;;
    3)
        read -r -p "Введите подстроку/шаблон названия компании: " pat
        python3 python/delete_videos.py --pattern "$pat" --dry-run
        python3 python/delete_videos.py --pattern "$pat"
        ;;
    4)
        read -r -p "Введите название компании (или ALL для всех): " scope
        if [[ "$scope" == "ALL" || "$scope" == "all" ]]; then
            python3 python/delete_videos.py --all --only-processed
        else
            python3 python/delete_videos.py --company "$scope" --only-processed
        fi
        ;;
    5)
        read -r -p "Удалить также файлы с диска? (y/N): " delfiles
        if [[ "$delfiles" =~ ^[Yy]$ ]]; then
            python3 python/delete_videos.py --all --delete-files
        else
            python3 python/delete_videos.py --all
        fi
        ;;
    0)
        exit 0
        ;;
    *)
        echo "[!] Неверный выбор."
        exit 1
        ;;
esac
