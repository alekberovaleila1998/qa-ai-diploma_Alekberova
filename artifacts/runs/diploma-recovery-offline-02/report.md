# Offline recovery/checkpoint demonstration

Ручные синтетические fixtures; OpenCode, LLM и Judge не запускались.
Это проверка механики, не агентный eval.

Recovery mechanics: PASS. Pre-write checkpoint: PASS.
Parent PARTIAL сохранён неизменным; новый run дополнил Qase с сохранением Jira ID.
В отдельном tamper run первая запись отклонена после подмены harness; сущностей 0.
