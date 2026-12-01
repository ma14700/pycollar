import tempfile
import unittest
from pathlib import Path
from uuid import uuid4
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from server import main
from server.core.simulation_history import save_snapshot


class SimulationHistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        engine=create_engine(f'sqlite:///{Path(self.tmp.name) / "records.db"}',connect_args={'check_same_thread':False})
        main.SimulationRecord.__table__.create(engine)
        self.addCleanup(engine.dispose)
        sessions=sessionmaker(bind=engine)
        def db():
            session=sessions()
            try: yield session
            finally: session.close()
        main.app.dependency_overrides[main.get_db]=db
        self.addCleanup(main.app.dependency_overrides.clear)
        self.db=sessions()
        self.addCleanup(self.db.close)
        self.id=str(uuid4())
        self.data={'revision':1,'symbol':'JM2701','data_provider':'gm','synthesize_60':True,
                   'start_date':'2026-08-01 09:00:00','current_time':'2026-08-03 10:00:00',
                   'current_price':110,'initial_cash':10000,'balance':9990,'multiplier':10,'margin_rate':0.1,'fee':5,
                   'position':{'direction':1,'price':100,'size':2,'date':'2026-08-03 09:00:00','entryFee':10},
                   'orders':[{'date':'2026-08-03 09:00:00','action':'开多','price':100,'size':2,'fee':10,'pnl':None}]}

    def test_v1_migration_backfills_existing_snapshots(self):
        import json
        from server.core.migrations import upgrade_database
        from server.core.simulation_history import simulation_page
        engine = create_engine('sqlite://')
        self.addCleanup(engine.dispose)
        with engine.begin() as connection:
            connection.exec_driver_sql('CREATE TABLE backtest_records(id INTEGER, strategy_name TEXT, detail_data JSON)')
            connection.exec_driver_sql('CREATE TABLE schema_migrations(version INTEGER PRIMARY KEY)')
            connection.exec_driver_sql('INSERT INTO schema_migrations VALUES (1)')
            connection.exec_driver_sql('CREATE TABLE simulation_records(id TEXT, created_at TEXT, updated_at TEXT, payload JSON)')
            original = json.dumps(self.data)
            connection.exec_driver_sql('INSERT INTO simulation_records VALUES (?,?,?,?)',
                                       (self.id,'2026-08-03','2026-08-03',original))
        self.assertEqual(upgrade_database(engine), 2)
        self.assertEqual(upgrade_database(engine), 2)
        with sessionmaker(bind=engine)() as db:
            row, = simulation_page(db)['items']
            self.assertEqual((row['id'],row['unrealized'],row['order_count']), (self.id,200,1))
            self.assertEqual(db.connection().exec_driver_sql('SELECT payload FROM simulation_records').scalar_one(), original)

    def test_saved_positions_and_completed_trade_statistics(self):
        put=main.put_simulation_record(self.id,main.SimulationSnapshot(**self.data),self.db)
        self.assertEqual(put['status'],'saved')
        row=main.list_simulation_records(self.db)['items'][0]
        self.assertEqual((row['closed_trades'],row['win_rate'],row['unrealized'],row['equity']), (0,None,200,10190))
        self.assertTrue(row['has_position'])
        closed={**self.data,'revision':2,'balance':10180,'position':None,'orders':[
            {'date':'2026-08-03 10:00:00','action':'平多','price':110,'size':2,'fee':10,'pnl':180},*self.data['orders']]}
        self.assertEqual(main.put_simulation_record(self.id,main.SimulationSnapshot(**closed),self.db)['status'],'saved')
        # Delayed network requests must not revert a newer snapshot.
        with self.assertRaises(HTTPException) as conflict:
            main.put_simulation_record(self.id,main.SimulationSnapshot(**self.data),self.db)
        self.assertEqual(conflict.exception.status_code,409)
        self.db.expire_all()
        detail=main.get_simulation_record(self.id.upper(),self.db)
        self.assertEqual((detail['closed_trades'],detail['wins'],detail['win_rate'],detail['net_profit']),(1,1,100,180))
        self.assertFalse(detail['has_position'])
        self.assertEqual(len(detail['snapshot']['orders']),2)
        self.assertEqual(main.delete_simulation_record(self.id.replace('-',''),self.db)['status'],'deleted')
        with self.assertRaises(HTTPException) as error: main.get_simulation_record(self.id,self.db)
        self.assertEqual(error.exception.status_code,404)
        self.assertEqual(main.list_simulation_records(self.db)['items'],[])

    def test_win_rate_counts_flat_and_profit_loss_ratio_uses_trade_averages(self):
        closing = lambda date, pnl, action='平多': {'date':date,'action':action,'price':100,'size':1,'fee':0,'pnl':pnl}
        snapshot = {**self.data, 'position':None, 'balance':10020, 'orders':[
            closing('2026-08-03 12:00:00',40), closing('2026-08-03 11:00:00',-20,'减多'),
            closing('2026-08-03 10:00:00',0,'减多'), closing('2026-08-03 09:30:00',None,'加多'),
            *self.data['orders']]}
        main.put_simulation_record(self.id,main.SimulationSnapshot(**snapshot),self.db)
        row=main.get_simulation_record(self.id,self.db)
        self.assertEqual((row['closed_trades'],row['wins'],row['losses'],row['flat']),(3,1,1,1))
        self.assertEqual([order['action'] for order in row['snapshot']['orders']], ['平多','减多','减多','加多','开多'])
        self.assertAlmostEqual(row['win_rate'],100/3)
        self.assertEqual(row['profit_loss_ratio'],2)

    def test_weighted_source_is_preserved_for_history(self):
        snapshot = {**self.data, 'symbol':'JM0', 'data_source':'weighted'}
        main.put_simulation_record(self.id,main.SimulationSnapshot(**snapshot),self.db)
        row=main.get_simulation_record(self.id,self.db)
        self.assertEqual(row['data_source'],'weighted')
        self.assertEqual(row['snapshot']['data_source'],'weighted')

    def test_five_minute_period_is_saved_and_old_records_default_to_sixty(self):
        save_snapshot(self.db,self.id,1,self.data)
        self.assertEqual(main.get_simulation_record(self.id,self.db)['period'],'60')
        snapshot = main.SimulationSnapshot(**{**self.data,'revision':2,'period':'5','synthesize_60':False})
        main.put_simulation_record(self.id,snapshot,self.db)
        self.assertEqual(main.list_simulation_records(self.db)['items'][0]['period'],'5')
        self.assertEqual(main.get_simulation_record(self.id,self.db)['snapshot']['period'],'5')

    def test_snapshot_without_trades_can_be_saved(self):
        snapshot = {**self.data, 'position':None, 'balance':self.data['initial_cash'], 'orders':[]}
        main.put_simulation_record(self.id,main.SimulationSnapshot(**snapshot),self.db)
        row, = main.list_simulation_records(self.db)['items']
        self.assertEqual((row['id'],row['order_count'],row['closed_trades'],row['win_rate'],row['net_profit']),
                         (self.id,0,0,None,0))
        self.assertEqual(main.get_simulation_record(self.id,self.db)['snapshot']['orders'], [])

    def test_stop_settings_and_actual_fills_are_preserved(self):
        pending = {**self.data, 'position':{**self.data['position'], 'stopPrice':95, 'stopLots':5}}
        main.put_simulation_record(self.id,main.SimulationSnapshot(**pending),self.db)
        position = main.get_simulation_record(self.id,self.db)['snapshot']['position']
        self.assertEqual((position['stopPrice'],position['stopLots']),(95,5))
        filled = {**pending, 'revision':2, 'balance':9820, 'position':None, 'orders':[
            {'date':'2026-08-03 10:00:00','action':'平多','price':92,'size':2,'fee':10,'pnl':-180,'stopPrice':95},
            *pending['orders'],
        ]}
        main.put_simulation_record(self.id,main.SimulationSnapshot(**filled),self.db)
        self.db.expire_all()
        detail = main.get_simulation_record(self.id,self.db)
        order = detail['snapshot']['orders'][0]
        self.assertEqual((order['stopPrice'],order['size']),(95,2))
        self.assertEqual((detail['closed_trades'],detail['losses'],detail['net_profit']),(1,1,-180))

    def test_invalid_payloads_are_not_saved(self):
        with self.assertRaises(HTTPException) as error: main.put_simulation_record('not-a-uuid',main.SimulationSnapshot(**self.data),self.db)
        self.assertEqual(error.exception.status_code,400)
        with self.assertRaises(ValidationError): main.SimulationSnapshot(**{**self.data,'orders':self.data['orders']*10001})
        with self.assertRaises(ValidationError): main.SimulationSnapshot(**{**self.data,'initial_cash':0})

    def test_equal_revision_conflict_distinguishes_idempotent_retry(self):
        first = main.SimulationSnapshot(**self.data)
        main.put_simulation_record(self.id,first,self.db)
        saved = main.SimulationSnapshot(**{**self.data,'revision':2,'balance':10800})
        main.put_simulation_record(self.id,saved,self.db)
        self.assertEqual(main.put_simulation_record(self.id,saved,self.db)['status'],'saved')
        with self.assertRaises(HTTPException) as conflict:
            main.put_simulation_record(self.id,main.SimulationSnapshot(**{**self.data,'revision':2,'balance':9800}),self.db)
        self.assertEqual(conflict.exception.status_code,409)
        self.assertEqual(main.get_simulation_record(self.id,self.db)['snapshot']['balance'],10800)

    def test_simulation_pages_use_matching_global_stats_and_do_not_return_orders(self):
        for symbol, balance, provider in [('JM2701',9900,'gm'),('JM2705',10200,'gm'),('RB2701',11000,'tqsdk')]:
            payload=main.SimulationSnapshot(**{**self.data,'symbol':symbol,'balance':balance,
                                              'data_provider':provider,'position':None,'orders':[]})
            main.put_simulation_record(str(uuid4()),payload,self.db)
        request = {'limit':1,'query':'jm','provider':'gm','position':False,'sort':'return_pct','direction':'desc'}
        first=main.list_simulation_records(self.db,page=1,**request)
        second=main.list_simulation_records(self.db,page=2,**request)
        self.assertEqual([first['items'][0]['symbol'],second['items'][0]['symbol']],['JM2705','JM2701'])
        self.assertEqual(first['total'],2)
        self.assertEqual(first['stats']['realized'],100)
        self.assertNotIn('snapshot',first['items'][0])
