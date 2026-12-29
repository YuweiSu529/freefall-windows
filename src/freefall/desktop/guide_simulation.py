"""Inert illustrated tours for the running assistant and post-task actions."""

MOVE = "此处为模拟示例。默认按 Ctrl+Alt+Space 显示或隐藏悬浮条。拖动左侧标志可以移位，松手后会记住位置。"
MENU = "点右侧菜单打开主窗口。关闭主窗口会保留托盘图标，右键点击图标可打开队列、历史或完全退出。"
EXPAND = "运行时看状态和计时。点箭头展开最近操作、轮次和用量，也可补充指令。再次点击可收起，任务会继续。"
PAUSE = "点暂停或按默认快捷键 Ctrl+Alt+P。检测到手动接管后也会暂停。核对目标窗口，再点继续，让助手重新观察。"
APPROVE = "弹出确认时先核对操作、目标和是否已经执行。只在确定时允许本次操作，拿不准就拒绝。自动同意可能跳过确认。"
ADD = "选择补充指令，输入「只查今年」并提交，保留原目标。助手提问时也可在这里回复。密码和验证码请在目标应用内填写。"
CHANGE = "要改查年假，选「更改目标」并提交完整的新要求。替换目标不会撤销已经完成的操作。"
QUEUE = "另有一件事就选「加入队列」再提交。它会成为独立任务。若队列已暂停，请去任务队列核对顺序并手动继续。"
VOICE = "按住麦克风或默认 Ctrl+Alt+V 说话，松开后校对转写，再点箭头提交。录音会发给所选网关，请避开敏感信息。"
STOP = "点红色方块停止当前任务。紧急时连按两次 Esc。确认已停止后检查实际界面，已发生的操作不会自动撤销。"
STATUS = "先看状态和模式。预演只给出计划，没有控制桌面。若显示「结果未核实」或「部分完成」，请先到原应用检查。"
ANSWER = "这张模拟卡给出 13.5 小时的示例答案。真实任务会在这里显示回答或错误。关闭后可在历史记录里双击任务重看。"
COPY = "点击后，回答或错误会进入系统剪贴板。粘贴到其他应用前，先检查接收对象和内容。这个示例不会复制任何内容。"
EVIDENCE = "有本地截图时才会显示此按钮。打开后对照局部画面核实答案。敏感或无法准确定位的画面会跳过留图。"
FOLLOW = "继续提问会带入上次任务和结果摘要。补写问题后再提交。若要换话题，先点「移除上下文」。"
TRACE = "按时间查看操作顺序。若目标未达成，找到最后一次成功的步骤，再回原应用确认停在何处。"
USAGE = "查看耗时、轮数和请求数。展开的明细还列出进程资源和模型用量。网关未回报的费用不能按零计算。"
RESUME = "中断后若有此按钮，先核对现场。点击会提交原任务和进度摘要，再从新画面判断下一步。请勿重复提交或付款。"
RETRY = "无法接续时可编辑后重试。原任务会回填到工作台，先删掉已完成的步骤，明确剩余目标，再手动提交。"

STRINGS = {
    MOVE: (
        "這裡是模擬範例。預設按 Ctrl+Alt+Space 顯示或隱藏浮動列。拖曳左邊標誌移動，放開後會記住位置。",
        "This is a demo. By default, Ctrl+Alt+Space shows or hides the bar. Drag the logo on the left and release to save its position.",
        "これはデモです。初期設定では Ctrl+Alt+Space でバーを表示・非表示にできます。左のロゴをドラッグして離すと位置が保存されます。",
        "모의 예시입니다. 기본 키 Ctrl+Alt+Space로 바를 표시하거나 숨길 수 있습니다. 왼쪽 로고를 끌어 놓으면 위치가 저장됩니다.",
        "Exemple simulé. Par défaut, Ctrl+Alt+Espace affiche ou masque la barre. Faites glisser le logo de gauche et relâchez-le pour mémoriser la position.",
        "Dies ist eine Demo. Mit Strg+Alt+Leertaste blenden Sie die Leiste ein oder aus. Ziehen Sie das Logo links an die gewünschte Stelle. Die Position wird gespeichert.",
        "Es una simulación. De forma predeterminada, Ctrl+Alt+Espacio muestra u oculta la barra. Arrastra el logotipo de la izquierda y suéltalo para guardar su posición.",
        "Это пример. По умолчанию Ctrl+Alt+Пробел показывает или скрывает панель. Перетащите логотип слева и отпустите, чтобы сохранить положение.",
    ),
    MENU: (
        "按右側選單開啟主視窗。關閉主視窗後仍有系統匣圖示，按右鍵可開啟佇列、歷程或完全結束程式。",
        "Use the menu on the right to open the main window. After closing it, right-click the tray icon to open the queue, view history or quit Freefall.",
        "右のメニューからメイン画面を開きます。閉じた後もトレイのアイコンを右クリックしてキューや履歴を開いたり、終了したりできます。",
        "오른쪽 메뉴에서 기본 창을 여세요. 창을 닫은 후에도 트레이 아이콘을 우클릭해 대기열과 기록을 열거나 완전히 종료할 수 있습니다.",
        "Le menu à droite ouvre la fenêtre principale. Une fois celle-ci fermée, faites un clic droit sur l’icône de notification pour accéder à la file, à l’historique ou quitter.",
        "Das Menü rechts öffnet das Hauptfenster. Nach dem Schließen erreichen Sie per Rechtsklick auf das Infobereichssymbol die Warteschlange, den Verlauf oder die Option zum Beenden.",
        "El menú derecho abre la ventana principal. Tras cerrarla, haz clic derecho en el icono de la bandeja para ver la cola, abrir el historial o salir.",
        "Откройте главное окно через меню справа. После закрытия щёлкните правой кнопкой по значку в трее, чтобы открыть очередь, историю или выйти.",
    ),
    EXPAND: (
        "執行時可看狀態和計時。按箭頭展開最近操作、輪次與用量，也可補充指示。再按一次收起，工作會繼續。",
        "During a run, check the status and timer. Open the arrow to see recent steps, turns and usage or add instructions. Collapse it again without stopping the task.",
        "実行中は状態と経過時間を確認できます。矢印で最近の操作、ターン数、使用量を開き、指示も追加できます。閉じても処理は続きます。",
        "진행 상태와 시간을 확인하세요. 화살표를 눌러 최근 동작, 단계 수, 사용량을 확인하거나 지시를 추가하세요. 접어도 작업은 계속됩니다.",
        "Consultez l’état et le temps écoulé. La flèche affiche les étapes, les tours et la consommation, et permet de préciser la tâche. La replier laisse la tâche en cours.",
        "Status und Zeit stehen in der Leiste. Der Pfeil zeigt Schritte, Runden und Verbrauch. Dort können Sie Anweisungen ergänzen. Beim Zuklappen läuft die Aufgabe weiter.",
        "Consulta el estado y el tiempo. La flecha muestra pasos, turnos y consumo, y permite añadir instrucciones. Al plegar la barra, la tarea sigue en curso.",
        "Проверьте статус и таймер. Стрелка раскрывает шаги, число ходов и расход ресурсов. Здесь можно дополнить задачу. Сворачивание её не останавливает.",
    ),
    PAUSE: (
        "按暫停或預設快速鍵 Ctrl+Alt+P。偵測到手動接手也會暫停。確認目標視窗後按繼續，讓助理重新觀察。",
        "Click Pause or use the default Ctrl+Alt+P. Detected manual control also pauses the task. Check the target window, then resume to refresh the assistant’s view.",
        "一時停止を押すか、既定の Ctrl+Alt+P を使います。手動操作を検知した場合も停止します。対象ウィンドウを確認して再開すると画面を再確認します。",
        "일시 정지 버튼이나 기본 키 Ctrl+Alt+P를 누르세요. 직접 조작을 감지해도 멈춥니다. 대상 창을 확인하고 계속하면 화면을 다시 살핍니다.",
        "Cliquez sur Pause ou utilisez Ctrl+Alt+P par défaut. La reprise en main détectée suspend aussi la tâche. Vérifiez la fenêtre puis reprenez pour actualiser la vue.",
        "Pausieren Sie per Klick oder standardmäßig mit Strg+Alt+P. Erkannte manuelle Eingriffe pausieren ebenfalls. Prüfen Sie das Fenster und setzen Sie für eine neue Ansicht fort.",
        "Pulsa Pausa o usa Ctrl+Alt+P por defecto. Al detectar que tomas el control también se pausa. Revisa la ventana y reanuda para observarla de nuevo.",
        "Пауза — кнопкой или Ctrl+Alt+P по умолчанию. Если замечено ручное управление, задача тоже приостановится. Проверьте окно и продолжите для повторного просмотра.",
    ),
    APPROVE: (
        "出現確認視窗時，先核對動作、目標及是否已執行。確定才允許這一次，不確定就拒絕。自動同意可能略過確認。",
        "When prompted, check the action, its target and whether it already happened. Allow it once only if certain. Otherwise deny it. Auto-approval can skip the prompt.",
        "確認時は操作、対象、実行済みかを確認します。確信があれば今回のみ許可し、不明なら拒否します。自動承認では確認が省略される場合があります。",
        "확인 요청이 뜨면 동작과 대상, 이미 실행했는지 확인하세요. 확실할 때만 한 번 허용하고 아니면 거부하세요. 자동 승인 시 요청을 건너뛸 수 있습니다.",
        "Vérifiez l’action, la cible et si elle a déjà eu lieu. Autorisez une fois si vous êtes sûr. En cas de doute, refusez. L’approbation automatique peut ignorer cette étape.",
        "Prüfen Sie die Aktion, das Ziel und ob sie bereits erfolgt ist. Nur bei Gewissheit einmal zulassen, sonst ablehnen. Die automatische Freigabe kann die Nachfrage überspringen.",
        "Verifica la acción, el destino y si ya se ejecutó. Permítela una vez solo si tienes certeza. En caso de duda, recházala. La aprobación automática puede omitir la consulta.",
        "Проверьте действие и цель. Убедитесь, что оно ещё не выполнено. Если уверены, разрешите один раз, иначе откажите. Автоодобрение может пропустить запрос.",
    ),
    ADD: (
        "選補充指示，輸入「只查今年」後送出，保留原目標。助理提問時也可在這裡回覆。密碼和驗證碼請在目標程式內填寫。",
        "Select Add details, enter “This year only” and submit to keep the original goal. Reply here when asked. Enter passwords and codes in the target app.",
        "指示を追加で「今年のみ」などと送ると元の目標を維持します。質問にもここで回答できます。パスワードや認証コードは対象アプリに入力します。",
        "지시 추가에서 “올해만”을 입력해 보내면 기존 목표를 유지합니다. 질문에도 여기서 답하세요. 암호와 인증 코드는 대상 앱에 입력하세요.",
        "Choisissez Préciser puis envoyez « Cette année seulement » pour garder le même objectif. Répondez ici aux questions. Saisissez mots de passe et codes dans l’application cible.",
        "Wählen Sie Ergänzen und senden Sie „Nur dieses Jahr“, um das Ziel beizubehalten. Beantworten Sie hier auch Rückfragen. Passwörter und Codes gehören in die Zielanwendung.",
        "Elige Añadir detalles y envía «Solo este año» para mantener el objetivo. Responde aquí a las preguntas. Introduce contraseñas y códigos en la aplicación de destino.",
        "Выберите «Уточнить» и отправьте «Только за этот год». Цель сохранится. Здесь же отвечайте на вопросы. Пароли и коды вводите в целевом приложении.",
    ),
    CHANGE: (
        "若要改查年假，選「變更目標」並送出完整新要求。替換目標不會復原已完成的操作。",
        "To check annual leave instead, choose Change goal and submit the full new request. This does not undo earlier actions.",
        "年休の確認に切り替えるには「目標を変更」を選び、新しい依頼をすべて入力して送信します。実行済みの操作は元に戻りません。",
        "연차 조회로 바꾸려면 목표 변경을 선택해 새 요청 전체를 보내세요. 이미 완료된 동작은 취소되지 않습니다.",
        "Pour vérifier les congés annuels, choisissez Changer d’objectif et envoyez la nouvelle demande complète. Les actions déjà réalisées restent en vigueur.",
        "Wählen Sie Ziel ändern und senden Sie die vollständige neue Anfrage, etwa zum Jahresurlaub. Bereits erfolgte Aktionen werden nicht rückgängig gemacht.",
        "Para consultar las vacaciones, elige Cambiar objetivo y envía la solicitud nueva completa. Las acciones anteriores no se deshacen.",
        "Чтобы вместо этого проверить отпуск, выберите «Изменить цель» и отправьте полный новый запрос. Ранее выполненные действия сохранятся.",
    ),
    QUEUE: (
        "另有工作就選「加入佇列」再送出。它會成為獨立工作。若佇列已暫停，請到工作佇列確認順序並手動繼續。",
        "Choose Add to queue and submit a separate task. If the queue is paused, check the order on the queue page and resume it manually.",
        "別件なら「キューに追加」を選んで送信します。一時停止中のキューは一覧で順番を確認し、手動で再開してください。",
        "별도 작업은 대기열에 추가를 선택하고 보내세요. 대기열이 일시 정지되면 순서를 확인하고 직접 다시 시작하세요.",
        "Choisissez Ajouter à la file et envoyez une tâche distincte. Si la file est suspendue, vérifiez l’ordre des tâches puis relancez-la manuellement.",
        "Wählen Sie Einreihen und senden Sie eine eigene Aufgabe. Bei pausierter Warteschlange prüfen Sie die Reihenfolge und setzen sie manuell fort.",
        "Elige Añadir a la cola y envía una tarea aparte. Si la cola está en pausa, comprueba el orden y reanúdala manualmente.",
        "Выберите «В очередь» и отправьте отдельную задачу. Если очередь приостановлена, проверьте порядок и возобновите её вручную.",
    ),
    VOICE: (
        "按住麥克風或預設 Ctrl+Alt+V 說話，放開後校對轉寫，再按箭頭送出。錄音會傳到所選閘道，請避開敏感資訊。",
        "Hold the mic or Ctrl+Alt+V by default. Release, review the transcript and click the arrow to submit. Audio goes to the selected gateway. Avoid private details.",
        "マイクまたは既定の Ctrl+Alt+V を長押しします。離して文字を確認し、矢印で送信します。音声はゲートウェイに届くため機密情報は避けてください。",
        "마이크나 기본 키 Ctrl+Alt+V를 누르고 말하세요. 놓은 뒤 문구를 확인하고 화살표로 보내세요. 녹음은 게이트웨이로 전송되므로 민감한 정보를 피하세요.",
        "Maintenez le micro ou Ctrl+Alt+V par défaut. Relâchez, relisez et cliquez sur la flèche. L’audio est envoyé à la passerelle. Évitez les données privées.",
        "Halten Sie das Mikrofon oder standardmäßig Strg+Alt+V gedrückt. Loslassen, Text prüfen und per Pfeil senden. Audio geht ans Gateway. Vermeiden Sie private Angaben.",
        "Mantén pulsado el micro o Ctrl+Alt+V por defecto. Suelta, revisa el texto y pulsa la flecha. El audio se envía a la puerta de enlace. Evita datos privados.",
        "Удерживайте микрофон или Ctrl+Alt+V по умолчанию. Отпустите, проверьте текст и нажмите стрелку. Запись уйдёт на шлюз, избегайте личных данных.",
    ),
    STOP: (
        "按紅色方塊停止目前工作。緊急時連按兩次 Esc。確認停止後檢查實際畫面，已執行的操作不會自動復原。",
        "Click the red square to stop. For an emergency stop, press Esc twice. Check the screen after it stops. Previous actions are not rolled back.",
        "赤い四角で停止します。緊急時は Esc を 2 回押します。停止後は実際の画面を確認してください。完了した操作は自動で元に戻りません。",
        "빨간 사각형을 눌러 정지하세요. 긴급 시 Esc를 두 번 누르세요. 정지 후 실제 화면을 확인하세요. 앞선 작업은 자동으로 취소되지 않습니다.",
        "Cliquez sur le carré rouge pour arrêter. En urgence, appuyez deux fois sur Échap. Vérifiez ensuite l’écran, car les actions passées ne sont pas annulées.",
        "Zum Stoppen auf das rote Quadrat klicken. Im Notfall zweimal Esc drücken. Prüfen Sie danach den Bildschirm. Bereits erfolgte Aktionen bleiben bestehen.",
        "Pulsa el cuadrado rojo para detener. En una emergencia, pulsa Esc dos veces. Comprueba la pantalla después. Las acciones previas no se deshacen.",
        "Нажмите красный квадрат для остановки. Для экстренной остановки дважды нажмите Esc. Затем проверьте экран. Выполненные действия не отменяются.",
    ),
    STATUS: (
        "先看狀態和模式。預演只給計畫，沒有控制桌面。若顯示「結果未核實」或「部分完成」，請先回原程式檢查。",
        "Check status and mode first. Preview only plans. If a result is unverified or partial, check the original app before taking another action.",
        "最初に状態とモードを確認します。プレビューは計画のみです。未確認や一部完了の場合は、先に元のアプリで確認してください。",
        "상태와 모드를 확인하세요. 미리보기는 계획만 만듭니다. 미확인 또는 부분 완료 시 원래 앱에서 먼저 확인하세요.",
        "Vérifiez l’état et le mode. L’aperçu prépare un plan. En cas de résultat non vérifié ou partiel, contrôlez d’abord l’application cible.",
        "Prüfen Sie Status und Modus. Die Vorschau plant nur. Prüfen Sie unbestätigte oder teilweise Ergebnisse zuerst in der Zielanwendung.",
        "Revisa el estado y el modo. La vista previa solo planifica. Si el resultado es parcial o no está verificado, compruébalo en la aplicación original.",
        "Сначала проверьте режим и статус. Предпросмотр даёт только план. Непроверенный или частичный результат сверьте с исходным приложением.",
    ),
    ANSWER: (
        "這張模擬卡顯示 13.5 小時的範例答案。實際工作會在這裡顯示回答或錯誤。關閉後可在歷程按兩下工作重看。",
        "This demo shows 13.5 hours. Real cards show the answer or error here. After closing a card, double-click the task in History to reopen it.",
        "このデモでは 13.5 時間と表示されます。実際の回答やエラーもここに表示されます。閉じても履歴でタスクをダブルクリックすれば再表示できます。",
        "이 예시의 결과는 13.5시간입니다. 실제 답변이나 오류도 여기에 표시됩니다. 닫은 뒤 기록에서 작업을 두 번 클릭해 다시 여세요.",
        "La démo indique 13,5 h. La réponse ou l’erreur apparaît ici. Après fermeture, double-cliquez sur la tâche dans l’historique pour la revoir.",
        "Die Demo zeigt 13,5 Stunden. Hier sehen Sie die Antwort oder einen Fehler. Öffnen Sie die Karte erneut per Doppelklick im Verlauf.",
        "La demo muestra 13,5 horas. Aquí verás la respuesta o el error. Tras cerrar, haz doble clic en la tarea del historial para volver a verla.",
        "В примере осталось 13,5 часа. Здесь появится ответ или ошибка. После закрытия дважды нажмите на задачу в истории, чтобы открыть карточку.",
    ),
    COPY: (
        "按一下會將回答或錯誤複製到系統剪貼簿。貼到其他程式前請確認對象與內容。此範例不會真的複製。",
        "This copies the answer or error to the system clipboard. Check the recipient and content before pasting. This example copies nothing.",
        "回答またはエラーをクリップボードにコピーします。貼り付け前に宛先と内容を確認してください。ここでは実際にコピーしません。",
        "답변이나 오류를 시스템 클립보드로 복사합니다. 붙여넣기 전에 대상과 내용을 확인하세요. 이 예시는 실제로 복사하지 않습니다.",
        "Le bouton copie la réponse ou l’erreur dans le presse-papiers. Vérifiez le destinataire et le contenu avant de coller. Cette démo ne copie rien.",
        "Kopiert die Antwort oder Fehlermeldung in die Zwischenablage. Vor dem Einfügen Empfänger und Inhalt prüfen. Die Demo kopiert nichts.",
        "Copia la respuesta o el error al portapapeles. Revisa el destinatario y el contenido antes de pegar. Esta demo no copia nada.",
        "Кнопка копирует ответ или ошибку в буфер обмена. Перед вставкой проверьте получателя и текст. В примере ничего не копируется.",
    ),
    EVIDENCE: (
        "只有本機存有截圖時才會顯示。開啟後比對局部畫面核對答案。敏感或無法準確定位的畫面會略過擷取。",
        "This appears only for a saved screenshot. Compare the cropped image with the answer. Sensitive or unclear regions are skipped.",
        "ローカルに画像があるときだけ表示されます。部分画像と回答を照合します。機密性が高い場合や範囲が不明な場合は保存を省きます。",
        "저장된 화면이 있을 때만 표시됩니다. 캡처된 영역과 답변을 비교하세요. 민감하거나 위치가 불분명한 영역은 건너뜁니다.",
        "Ce bouton apparaît si une capture est disponible. Comparez la zone enregistrée à la réponse. Les zones sensibles ou mal délimitées sont ignorées.",
        "Nur bei gespeichertem Bildschirmfoto sichtbar. Vergleichen Sie den Ausschnitt mit der Antwort. Sensible oder unklare Bereiche werden ausgelassen.",
        "Solo aparece con una captura guardada. Compara el recorte con la respuesta. Se omiten áreas sensibles o difíciles de localizar.",
        "Кнопка доступна при наличии снимка. Сравните фрагмент экрана с ответом. Чувствительные или неточно определённые области пропускаются.",
    ),
    FOLLOW: (
        "繼續提問會帶入上次工作和結果摘要。補上問題後再送出。要換話題請先按「清除上下文」。",
        "Follow-up includes the previous task and a summary of its result. Write your question and submit. To change topics, clear the context first.",
        "追加質問では前のタスクと結果の要約を引き継ぎます。質問を入力して送信します。別の話題なら先に文脈を削除します。",
        "추가 질문에 이전 작업과 결과 요약이 포함됩니다. 질문을 입력해 보내세요. 주제를 바꿀 때는 먼저 맥락을 삭제하세요.",
        "Le suivi reprend la tâche et un résumé du résultat. Saisissez votre question puis envoyez-la. Pour changer de sujet, effacez le contexte.",
        "Die Rückfrage übernimmt die Aufgabe und eine Zusammenfassung. Schreiben Sie die Frage und senden Sie sie ab. Bei Themenwechsel zuerst den Kontext löschen.",
        "El seguimiento incluye la tarea y un resumen. Escribe la pregunta y envíala. Para cambiar de tema, borra primero el contexto.",
        "В уточнение войдут задача и краткий итог. Введите и отправьте вопрос. Для смены темы сначала очистите контекст.",
    ),
    TRACE: (
        "依時間檢視操作順序。若目標未達成，找出最後成功的步驟，再回原程式確認停在哪裡。",
        "Read the steps in time order. If the goal was missed, find the last successful step and check where the original app stopped.",
        "操作を時系列で確認します。未完了なら最後に成功した手順を探し、元のアプリで現在位置を確認します。",
        "시간순으로 동작을 확인하세요. 목표를 달성하지 못했다면 마지막 성공 단계를 찾아 원래 앱에서 멈춘 곳을 확인하세요.",
        "Suivez les étapes dans l’ordre. Si l’objectif est manqué, repérez la dernière étape réussie et vérifiez où en est l’application.",
        "Prüfen Sie die Schritte in zeitlicher Reihenfolge. Wurde das Ziel verfehlt, suchen Sie den letzten erfolgreichen Schritt und prüfen Sie den Stand in der Anwendung.",
        "Revisa los pasos en orden. Si no se logró el objetivo, localiza el último paso correcto y comprueba dónde se detuvo la aplicación.",
        "Шаги даны по времени. Если цель не достигнута, найдите последний успешный шаг и проверьте, где остановилось приложение.",
    ),
    USAGE: (
        "檢視耗時、輪次與請求數。明細也列出程序資源和模型用量。閘道未回報的費用不能算成零。",
        "Check elapsed time, turns and requests. Details also show process and model usage. Missing cost data does not mean zero cost.",
        "経過時間、ターン数、リクエスト数を確認します。詳細にはプロセスとモデルの使用量も表示されます。未報告の費用はゼロとは限りません。",
        "경과 시간, 단계 수, 요청 수를 확인하세요. 세부 정보에는 프로세스 및 모델 사용량도 표시됩니다. 비용 미보고는 무료라는 뜻이 아닙니다.",
        "Vérifiez durée, tours et requêtes. Les détails indiquent les ressources et l’usage des modèles. Un coût absent ne signifie pas gratuit.",
        "Prüfen Sie Zeit, Runden und Anfragen. Details zeigen auch Ressourcen- und Modellverbrauch. Fehlende Kostenangaben bedeuten nicht null Kosten.",
        "Consulta duración, turnos y solicitudes. Los detalles incluyen el consumo de procesos y modelos. Un coste no informado no equivale a cero.",
        "Сверьте время, число ходов и запросов. В деталях виден расход ресурсов и моделей. Отсутствие данных о цене не означает нулевую стоимость.",
    ),
    RESUME: (
        "中斷後若出現此按鈕，先確認現況。按下會送出原工作和進度摘要，再依新畫面判斷下一步。請避免重複送出或付款。",
        "If offered after interruption, check the screen first. Clicking submits the task with its progress and reassesses the screen. Avoid duplicate payments or submissions.",
        "中断後に表示されたら、まず現状を確認します。押すと元のタスクと進捗を送信し、新しい画面で再判断します。重複送信や二重払いに注意してください。",
        "중단 후 이 버튼이 보이면 화면을 먼저 확인하세요. 누르면 작업과 진행 요약을 전송하고 화면을 다시 판단합니다. 중복 제출과 결제에 주의하세요.",
        "Après une interruption, vérifiez l’écran. Ce bouton soumet la tâche et son avancement pour réévaluer l’écran. Évitez les doubles envois ou paiements.",
        "Prüfen Sie nach einem Abbruch den Bildschirm. Diese Option sendet Aufgabe und Fortschritt zur erneuten Prüfung. Doppelte Zahlungen und Eingaben vermeiden.",
        "Tras una interrupción, revisa la pantalla. Este botón envía tarea y progreso para evaluar el estado actual. Evita envíos o pagos duplicados.",
        "После прерывания проверьте экран. Кнопка отправляет задачу с прогрессом и запускает повторную оценку экрана. Не допускайте повторных платежей и отправок.",
    ),
    RETRY: (
        "無法接續時可編輯後重試。原工作會填回工作台，先刪去已完成步驟，寫清剩餘目標再手動送出。",
        "If resuming is unavailable, edit and retry. The task returns to the editor. Remove completed work, describe what remains, then submit manually.",
        "再開できない場合は編集して再試行します。入力欄に戻った依頼から完了済みの手順を除き、残りの目標を明記して送信します。",
        "계속할 수 없으면 수정 후 재시도하세요. 편집기에 돌아온 작업에서 마친 단계는 빼고 남은 목표를 적어 직접 제출하세요.",
        "Si la reprise est indisponible, modifiez la tâche dans l’éditeur. Retirez les étapes terminées, précisez ce qui reste puis relancez manuellement.",
        "Falls Fortsetzen fehlt, bearbeiten Sie den Auftrag. Entfernen Sie im Eingabefeld erledigte Schritte, beschreiben Sie den Rest und senden Sie ihn erneut.",
        "Si no puedes reanudar, edita la tarea. Se abrirá en el editor. Quita los pasos realizados, describe lo pendiente y envíala de nuevo.",
        "Если продолжить нельзя, откройте задачу в редакторе. Удалите уже выполненные шаги, укажите, что осталось, и отправьте вручную.",
    ),
}


def create_simulation(main, topic):
    """Return an unparented sample page and focus targets, without opening any live surface."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

    # Reuse only stateless artwork, never the live FloatingBar or ResultCard.
    from .overlay import _Emblem, _Icon

    page = QWidget()
    page.setAttribute(Qt.WA_TransparentForMouseEvents)
    layout = QVBoxLayout(page)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(14)
    layout.addStretch(1)

    def card():
        panel = QFrame()
        panel.setFixedWidth(528)
        panel.setObjectName("card")
        box = QVBoxLayout(panel)
        box.setContentsMargins(16, 15, 16, 15)
        box.setSpacing(11)
        layout.addWidget(panel, alignment=Qt.AlignHCenter)
        return box

    def label(text, style=""):
        part = QLabel(text)
        part.setObjectName(style)
        part.setTextFormat(Qt.PlainText)
        return part

    def button(text, primary=False):
        part = QPushButton(text)
        part.setFocusPolicy(Qt.NoFocus)
        part.setAutoDefault(False)
        part.setStyleSheet("padding:6px 9px; font-size:13px;")
        if primary:
            part.setObjectName("primary")
        return part

    def glyph(kind, caption):
        part = _Icon(kind, caption)
        part.dark = main.ui.dark
        part.setProperty("i18n_skip", False)
        part.setAccessibleName(caption)
        part.setToolTip(caption)
        return part

    def line(box, *items):
        row = QHBoxLayout()
        row.setSpacing(7)
        for item in items:
            if item is None:
                row.addStretch()
            else:
                row.addWidget(item)
        box.addLayout(row)

    if topic == "bar":
        bar = card()
        mark = _Emblem()
        menu = glyph("menu", "打开 Freefall 主窗口")
        more = glyph("more", "展开进度和补充指令")
        pause = glyph("pause", "暂停任务")
        stop = glyph("stop", "停止任务")
        line(bar, mark, label("模拟演示", "status"), label("执行中", "sectionTitle"),
             None, label("00:18", "muted"), pause, stop, more, menu)
        line(bar, label("00:12", "hint"), label("进入假期余额页面", "muted"), None)
        line(bar, label("00:18", "hint"), label("滚动查找调休记录", "muted"), None)
        approve = button("允许本次操作")
        line(bar, label("需要确认", "status"), None, button("拒绝"), approve)

        layout.addStretch(3)
        drawer = card()
        change = button("更改目标")
        add = button("补充指令", True)
        queue = button("加入队列")
        mic = glyph("mic", "按住说话")
        line(drawer, label("需要协助", "status"), None, label("演示", "hint"))
        line(drawer, label("请选择要查询的年度（模拟）"), None)
        line(drawer, add, change, queue, None)
        line(drawer, label("输入回复后继续…", "muted"), None, mic, glyph("send", "提交任务"))
        steps = (
            (mark, "float", "显示悬浮条", MOVE),
            (menu, "list", "打开控制台", MENU),
            (more, "list", "最近操作", EXPAND),
            (pause, "clock", "暂停或继续", PAUSE),
            (approve, "check", "需要确认", APPROVE),
            (add, "task", "补充指令", ADD),
            (change, "route", "更改目标", CHANGE),
            (queue, "queue", "加入队列", QUEUE),
            (mic, "mic", "按住说话", VOICE),
            (stop, "float", "停止任务", STOP),
        )
    elif topic == "result":
        result = card()
        status = label("已完成", "sectionTitle")
        status.setStyleSheet("color:" + ("#37bd96" if main.ui.dark else "#0b876e"))
        answer = label("剩余调休 13.5 小时", "metric")
        answer.setWordWrap(True)
        copy = button("复制结果")
        evidence = button("查看依据")
        follow = button("继续提问", True)
        line(result, status, None, label("模拟演示", "status"))
        result.addWidget(answer)
        line(result, copy, evidence, None, follow, button("关闭"))

        layout.addStretch(3)
        detail = card()
        timeline = label("操作时间线", "sectionTitle")
        usage = label("执行进程用量", "muted")
        resume = button("从当前画面继续", True)
        retry = button("编辑后重试")
        line(detail, timeline, None, label("演示", "hint"))
        line(detail, label("00:18", "hint"), label("滚动查找调休记录", "muted"), None)
        line(detail, usage, None, label("00:24   ·   1,240 Token", "muted"))
        line(detail, label("意外中断", "status"), None, resume)
        line(detail, label("结果未核实", "status"), None, retry)
        steps = (
            (status, "check", "结果", STATUS),
            (answer, "task", "打开详情", ANSWER),
            (copy, "list", "复制结果", COPY),
            (evidence, "check", "查看依据", EVIDENCE),
            (follow, "task", "继续提问", FOLLOW),
            (timeline, "history", "操作时间线", TRACE),
            (usage, "usage", "执行进程用量", USAGE),
            (resume, "route", "从当前画面继续", RESUME),
            (retry, "task", "编辑后重试", RETRY),
        )
    else:
        raise ValueError("Unexpected simulation topic")
    layout.addStretch(1)
    return page, steps
